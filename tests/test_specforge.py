import copy
import importlib.util
import json
from pathlib import Path

import httpx
import pytest
import yaml

from emberforge.exceptions import ContractViolation
from emberforge.gateway import Gateway
from emberforge.schemas import Requirements, SpecBundle
from emberforge.specforge import generate_spec, load_requirements, save_spec
from emberforge.store import Store
from emberforge.validation.contract_validator import check_spec

ROOT = Path(__file__).resolve().parents[1]

TODO_SCHEMA = {"type": "object", "properties": {"id": {"type": "integer"}, "title": {"type": "string"}}}
GOOD_SPEC = {
    "openapi": "3.1.0",
    "info": {"title": "Todo API", "version": "1.0.0"},
    "components": {"securitySchemes": {"BearerAuth": {"type": "http", "scheme": "bearer"}}},
    "paths": {
        "/todos": {
            "post": {
                "operationId": "create_todo", "summary": "Create a todo",
                "security": [{"BearerAuth": []}],
                "requestBody": {"content": {"application/json": {"schema": TODO_SCHEMA}}},
                "responses": {"201": {"description": "Created"}, "400": {"description": "Bad JSON"},
                              "401": {"description": "No token"}, "422": {"description": "Invalid"}},
            },
        },
        "/todos/{todo_id}": {
            "get": {
                "operationId": "get_todo", "summary": "Read a todo",
                "security": [{"BearerAuth": []}],
                "parameters": [{"name": "todo_id", "in": "path", "required": True,
                                "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "OK"}, "401": {"description": "No token"},
                              "404": {"description": "Missing"}, "422": {"description": "Invalid"}},
            },
        },
    },
}
GOOD_CRITERIA = [
    {"id": "AC-1", "text": "Creating a todo returns 201", "endpoints": ["POST /todos"]},
    {"id": "AC-2", "text": "An unknown todo returns 404", "endpoints": ["GET /todos/{todo_id}"]},
]


def bundle(spec=None, criteria=None) -> SpecBundle:
    return SpecBundle(openapi=spec or copy.deepcopy(GOOD_SPEC), criteria=criteria or GOOD_CRITERIA)


def broken(mutate) -> dict:
    spec = copy.deepcopy(GOOD_SPEC)
    mutate(spec)
    return spec


# contract checks ---------------------------------------------------------------------
def test_good_spec_passes():
    check = check_spec(bundle())
    assert check.ok, check.problems
    assert check.warnings == []


def test_real_fastapi_spec_passes():
    """The sample app's own generated document must satisfy the rules SpecForge is held to."""
    path = ROOT / "examples" / "todo_api" / "app" / "main.py"
    spec_ = importlib.util.spec_from_file_location("sample_main", path)
    module = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(module)
    check = check_spec(bundle(spec=module.app.openapi(), criteria=[
        {"id": "AC-1", "text": "list", "endpoints": ["GET /todos"]}]))
    assert check.ok, check.problems
    assert any("DELETE /todos/{todo_id}" in w for w in check.warnings)  # uncovered: warning only


@pytest.mark.parametrize("mutate, expected", [
    (lambda s: s.update(openapi="2.0"), "3.0.x or 3.1.x"),
    (lambda s: s["info"].pop("version"), "invalid OpenAPI"),
    (lambda s: s.update(paths={}), "no operations"),
    (lambda s: s["paths"]["/todos"]["post"]["responses"].pop("201"), "no 2xx"),
    (lambda s: s["paths"]["/todos"]["post"]["responses"].pop("401"), "401"),
    (lambda s: s["paths"]["/todos/{todo_id}"]["get"]["responses"].pop("404"), "404"),
    (lambda s: [s["paths"]["/todos"]["post"]["responses"].pop(c) for c in ("400", "422")],
     "neither a 400 nor a 422"),
    (lambda s: s["paths"]["/todos"]["post"]["responses"].pop("400"), "does not declare a 400"),
    (lambda s: s["components"].pop("securitySchemes"), "not defined"),
])
def test_spec_problems_are_caught(mutate, expected):
    check = check_spec(bundle(spec=broken(mutate)))
    assert not check.ok
    assert any(expected in p for p in check.problems), check.problems


def test_global_security_is_honoured():
    def make_global(s):
        s["security"] = [{"BearerAuth": []}]
        del s["paths"]["/todos"]["post"]["security"]
        s["paths"]["/todos"]["post"]["responses"].pop("401")
    check = check_spec(bundle(spec=broken(make_global)))
    assert any("POST /todos: is protected" in p for p in check.problems)


@pytest.mark.parametrize("criteria, expected", [
    ([{"id": "AC-1", "text": "x", "endpoints": ["GET /nope"]}], "not in the spec"),
    ([{"id": "AC-1", "text": "x", "endpoints": []}], "not linked"),
    ([{"id": "AC-1", "text": "x", "endpoints": ["POST /todos"]},
      {"id": "AC-1", "text": "y", "endpoints": ["POST /todos"]}], "duplicate"),
])
def test_criteria_problems_are_caught(criteria, expected):
    check = check_spec(bundle(criteria=criteria))
    assert any(expected in p for p in check.problems), check.problems


def test_endpoint_references_are_normalised():
    check = check_spec(bundle(criteria=[
        {"id": "AC-1", "text": "x", "endpoints": ["post  /todos"]},
        {"id": "AC-2", "text": "y", "endpoints": ["GET /todos/{todo_id}"]}]))
    assert check.ok, check.problems


def test_uncovered_endpoint_is_a_warning():
    check = check_spec(bundle(criteria=[GOOD_CRITERIA[0]]))
    assert check.ok
    assert check.warnings == ["GET /todos/{todo_id}: no acceptance criterion covers this endpoint"]


# SpecForge with a stand-in model -------------------------------------------------------
def scripted_gateway(make_settings, tmp_path, answers: list[str]):
    """Gateway whose model returns `answers` in order; records the prompts it was sent."""
    sent = []

    def handler(request):
        sent.append(json.loads(request.content)["messages"][1]["content"])
        content = answers[len(sent) - 1]
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 100}})
    store = Store(tmp_path)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Gateway(make_settings(), store, client=client), sent, store


REQS = Requirements(text="Users manage their own todos.")
GOOD_ANSWER = json.dumps({"openapi": GOOD_SPEC, "criteria": GOOD_CRITERIA})


def test_good_answer_first_time(make_settings, tmp_path):
    gw, sent, store = scripted_gateway(make_settings, tmp_path, [GOOD_ANSWER])
    result, check = generate_spec(gw, run_id="r", requirements=REQS)
    assert check.ok and len(result.criteria) == 2
    assert len(sent) == 1 and "Users manage their own todos." in sent[0]
    assert store.run_cost("r")["calls"] == 1


def test_bad_answer_is_retried_with_the_problems(make_settings, tmp_path):
    bad = json.dumps({"openapi": broken(lambda s: s["paths"]["/todos"]["post"]["responses"].pop("401")),
                      "criteria": GOOD_CRITERIA})
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [bad, GOOD_ANSWER])
    _, check = generate_spec(gw, run_id="r", requirements=REQS)
    assert check.ok and len(sent) == 2
    assert "previous answer was rejected" in sent[1] and "does not declare a 401" in sent[1]


@pytest.mark.parametrize("first", ["not json", json.dumps({"openapi": GOOD_SPEC}),
                                   json.dumps({"openapi": GOOD_SPEC, "criteria": []})])
def test_malformed_answers_are_retried(first, make_settings, tmp_path):
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [first, GOOD_ANSWER])
    generate_spec(gw, run_id="r", requirements=REQS)
    assert len(sent) == 2


def test_gives_up_after_two_attempts(make_settings, tmp_path):
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, ["not json", "still not json", GOOD_ANSWER])
    with pytest.raises(ContractViolation, match="gave up after 2 attempts"):
        generate_spec(gw, run_id="r", requirements=REQS)
    assert len(sent) == 2  # never a third call


def test_save_spec_writes_files(tmp_path):
    b = bundle()
    save_spec(b, check_spec(b), tmp_path)
    assert yaml.safe_load((tmp_path / "spec.yaml").read_text())["info"]["title"] == "Todo API"
    assert [c["id"] for c in json.loads((tmp_path / "criteria.json").read_text())] == ["AC-1", "AC-2"]
    assert json.loads((tmp_path / "spec-check.json").read_text())["problems"] == []


def test_requirements_loading(tmp_path):
    assert "bearer token" in load_requirements(ROOT / "examples" / "requirements" / "todo.md").text
    (tmp_path / "empty.md").write_text("  \n")
    with pytest.raises(ValueError):
        load_requirements(tmp_path / "empty.md")


def test_prompt_matches_the_validator():
    """The prompt must ask for every response the validator requires."""
    prompt = ((ROOT / "emberforge" / "prompts" / "spec.md").read_text()
              + (ROOT / "emberforge" / "prompts" / "criteria.md").read_text())
    for needle in ["3.1.0", "401", "404", "422", "BearerAuth", "AC-1", "METHOD /path"]:
        assert needle in prompt


def test_validator_library_crash_is_a_warning_not_a_crash(monkeypatch):
    """Found by a real run: the library raised PointerToNowhere on a valid-looking spec."""
    import emberforge.validation.contract_validator as cv

    class Boom:
        def __init__(self, spec):
            pass

        def iter_errors(self):
            raise KeyError("components")
            yield  # pragma: no cover
    monkeypatch.setattr(cv, "OpenAPIV31SpecValidator", Boom)
    check = check_spec(bundle())
    assert check.ok, check.problems  # our own checks still pass on the good spec
    assert any("validator library failed" in w for w in check.warnings)
    bad = check_spec(bundle(spec=broken(lambda s: s["paths"]["/todos"]["post"]["responses"].pop("401"))))
    assert any("401" in p for p in bad.problems)  # and still catch real problems


def test_dangling_references_are_caught():
    """Found by real runs: the model left out `components` while paths still referred to it."""
    def ref_missing(s):
        s["paths"]["/todos"]["post"]["responses"]["201"]["content"] = {
            "application/json": {"schema": {"$ref": "#/components/schemas/Todo"}}}
    check = check_spec(bundle(spec=broken(ref_missing)))
    assert check.problems == ["/paths/~1todos/post/responses/201/content/application~1json/schema: "
                              "refers to #/components/schemas/Todo, which is not defined"] or \
        any("refers to #/components/schemas/Todo, which is not defined" in p for p in check.problems)

    def ref_present(s):
        ref_missing(s)
        s["components"]["schemas"] = {"Todo": TODO_SCHEMA}
    assert check_spec(bundle(spec=broken(ref_present))).ok


def test_prompt_asks_for_components_before_paths():
    prompt = (ROOT / "emberforge" / "prompts" / "spec.md").read_text()
    assert prompt.index("\ncomponents:") < prompt.index("\npaths:")
    assert "Return YAML only" in prompt


def test_string_detail_on_422_is_caught():
    """Found by a real run: the spec declared 422 detail as a string; FastAPI returns a list."""
    def string_422(s):
        s["components"]["schemas"] = {"Error": {"type": "object", "properties": {"detail": {"type": "string"}}}}
        s["paths"]["/todos"]["post"]["responses"]["422"]["content"] = {
            "application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}
    check = check_spec(bundle(spec=broken(string_422)))
    assert any("422 response declares 'detail' as a string" in p for p in check.problems)

    def list_422(s):
        s["components"]["schemas"] = {"HTTPValidationError": {"type": "object", "properties": {
            "detail": {"type": "array", "items": {"type": "object"}}}}}
        s["paths"]["/todos"]["post"]["responses"]["422"]["content"] = {
            "application/json": {"schema": {"$ref": "#/components/schemas/HTTPValidationError"}}}
    assert check_spec(bundle(spec=broken(list_422))).ok


def test_nested_criteria_are_lifted_out(make_settings, tmp_path):
    """Found by a real run: the model put criteria, assumptions and gaps inside the OpenAPI doc."""
    nested = {"openapi": {**GOOD_SPEC, "criteria": GOOD_CRITERIA, "assumptions": ["a"], "gaps": ["g"]}}
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [json.dumps(nested)])
    bundle, check = generate_spec(gw, run_id="r", requirements=REQS)
    assert check.ok and len(bundle.criteria) == 2 and bundle.assumptions == ["a"]
    assert "criteria" not in bundle.openapi and len(sent) == 1


def test_missing_paths_is_named_plainly(make_settings, tmp_path):
    """Found by a real run: the model stopped after components, with no paths at all."""
    no_paths = {"openapi": {k: v for k, v in GOOD_SPEC.items() if k != "paths"}}
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [json.dumps(no_paths), GOOD_ANSWER])
    generate_spec(gw, run_id="r", requirements=REQS)
    assert len(sent) == 2
    assert 'the document has no "paths"' in sent[1]


def test_two_calls_document_then_criteria(make_settings, tmp_path):
    """Normal flow: the first call returns only the OpenAPI document, the second the criteria."""
    doc_only = json.dumps(GOOD_SPEC)
    crit = json.dumps({"criteria": GOOD_CRITERIA, "assumptions": ["x"], "gaps": []})
    gw, sent, store = scripted_gateway(make_settings, tmp_path, [doc_only, crit])
    bundle, check = generate_spec(gw, run_id="r", requirements=REQS)
    assert check.ok and len(bundle.criteria) == 2 and bundle.assumptions == ["x"]
    assert len(sent) == 2 and '"paths"' in sent[1] and "Users manage their own todos." in sent[1]
    assert {s for (s,) in store.db.execute("SELECT stage FROM model_calls")} == {"spec-1", "criteria-1"}


def test_bad_criteria_retry_only_the_criteria_call(make_settings, tmp_path):
    doc_only = json.dumps(GOOD_SPEC)
    bad = json.dumps({"criteria": [{"id": "AC-1", "text": "x", "endpoints": ["GET /nope"]}]})
    good = json.dumps({"criteria": GOOD_CRITERIA})
    gw, sent, store = scripted_gateway(make_settings, tmp_path, [doc_only, bad, good])
    generate_spec(gw, run_id="r", requirements=REQS)
    assert len(sent) == 3 and "'GET /nope', which is not in the spec" in sent[2]
    assert [s for (s,) in store.db.execute("SELECT stage FROM model_calls ORDER BY id")] == \
        ["spec-1", "criteria-1", "criteria-2"]


def test_yaml_document_with_number_keys(make_settings, tmp_path):
    """The spec now comes back as YAML: unquoted status codes and versions must still work."""
    import yaml as _yaml
    text = _yaml.safe_dump(GOOD_SPEC, sort_keys=False).replace("'201':", "201:").replace("'401':", "401:")
    text = text.replace("version: 1.0.0", "version: 1.0")
    gw, sent, _ = scripted_gateway(make_settings, tmp_path,
                                   ["```yaml\n" + text + "```", json.dumps({"criteria": GOOD_CRITERIA})])
    bundle, check = generate_spec(gw, run_id="r", requirements=REQS)
    assert check.ok, check.problems
    assert "201" in bundle.openapi["paths"]["/todos"]["post"]["responses"]
    assert bundle.openapi["info"]["version"] == "1.0"


def test_leaked_schemas_are_moved_back(make_settings, tmp_path):
    """Found by a real run: schemas ended up next to `components` instead of inside it."""
    leaked = {**GOOD_SPEC, "TodoCreate": {"type": "object", "properties": {"title": {"type": "string"}}}}
    gw, _, _ = scripted_gateway(make_settings, tmp_path, [json.dumps(leaked), json.dumps({"criteria": GOOD_CRITERIA})])
    bundle, _ = generate_spec(gw, run_id="r", requirements=REQS)
    assert "TodoCreate" not in bundle.openapi
    assert "TodoCreate" in bundle.openapi["components"]["schemas"]


def test_invalid_yaml_is_retried(make_settings, tmp_path):
    gw, sent, _ = scripted_gateway(make_settings, tmp_path,
                                   ["paths: [unclosed", json.dumps(GOOD_SPEC), json.dumps({"criteria": GOOD_CRITERIA})])
    generate_spec(gw, run_id="r", requirements=REQS)
    assert "not valid YAML" in sent[1] and len(sent) == 3


def test_204_with_a_body_is_caught():
    """Found by the benchmark: a spec declared a JSON body for DELETE's 204 No Content."""
    def body_on_204(s):
        s["paths"]["/todos/{todo_id}"]["delete"] = {
            "operationId": "del", "summary": "d", "security": [{"BearerAuth": []}],
            "parameters": [{"name": "todo_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"204": {"description": "gone", "content": {"application/json": {"schema": {"type": "object"}}}},
                          "401": {"description": "x"}, "404": {"description": "x"}, "422": {"description": "x"}}}
    check = check_spec(bundle(spec=broken(body_on_204)))
    assert any("204 response declares a body" in p for p in check.problems)


def test_requirements_checklist_comes_with_the_criteria(make_settings, tmp_path):
    from emberforge.schemas import REQUIREMENT_AREAS, complete_checklist
    check = [{"area": "data", "status": "specified", "evidence": "a title of 1 to 100 characters"},
             {"area": "limits", "status": "partly", "evidence": "no maximum list size"},
             {"area": "edge cases", "status": "mostly", "evidence": "bad status: dropped, not fatal"},
             "not even an object"]
    crit = json.dumps({"criteria": GOOD_CRITERIA, "requirements_check": check})
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [json.dumps(GOOD_SPEC), crit])
    bundle, _ = generate_spec(gw, run_id="r", requirements=REQS)
    assert len(sent) == 2  # malformed checklist entries never cause a retry
    full = complete_checklist(bundle.requirements_check)
    assert [c.area for c in full] == list(REQUIREMENT_AREAS)
    status = {c.area: c.status for c in full}
    assert status["data"] == "specified" and status["limits"] == "partly"
    assert status["edge cases"] == "not assessed" and status["permissions"] == "not assessed"
    save_spec(bundle, check_spec(bundle), tmp_path)
    saved = json.loads((tmp_path / "requirements-review.json").read_text())
    assert len(saved["checklist"]) == 9


def test_prompts_ask_for_the_checklist_and_204_rule():
    crit = (ROOT / "emberforge" / "prompts" / "criteria.md").read_text()
    for area in ("data", "endpoints", "success responses", "errors", "authentication", "permissions",
                 "limits", "business rules", "edge cases"):
        assert area in crit
    assert "A 204 response has no body" in (ROOT / "emberforge" / "prompts" / "spec.md").read_text()
