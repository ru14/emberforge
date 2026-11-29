import copy
import json
import os
import stat

import pytest

from emberforge.exceptions import ContractViolation, ScenariosTampered
from emberforge.schemas import Scenario, ScenarioFile, SpecBundle
from emberforge.store import Store
from emberforge.testforge import scenariogen as sg
from test_specforge import GOOD_CRITERIA, GOOD_SPEC, scripted_gateway

ALICE = {"Authorization": "Bearer test-token-alice"}
BUNDLE = SpecBundle(openapi=GOOD_SPEC, criteria=GOOD_CRITERIA)


def sc(name, criteria=("AC-1",), tags=("functional",), steps=None, **kw) -> dict:
    return {"name": name, "criteria": list(criteria), "tags": list(tags),
            "steps": steps or [{"method": "POST", "path": "/todos", "headers": ALICE,
                                "json": {"title": "t"}, "expect": {"status": 201}}], **kw}


GOOD = [
    sc("create returns 201", tags=["functional", "positive"]),
    sc("read back a created todo", criteria=["AC-1", "AC-2"], tags=["business-logic"], steps=[
        {"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": "t"},
         "expect": {"status": 201}, "save": {"todo_id": "id"}},
        {"method": "GET", "path": "/todos/{todo_id}", "headers": ALICE, "expect": {"status": 200}}]),
    sc("unknown todo is 404", criteria=["AC-2"], tags=["error-handling", "negative"], steps=[
        {"method": "GET", "path": "/todos/99999?verbose=1", "headers": ALICE, "expect": {"status": 404}}]),
]


def problems_for(scenarios, bundle=BUNDLE):
    return sg.check_scenarios(ScenarioFile.model_validate({"scenarios": scenarios}), bundle)


# checks ------------------------------------------------------------------------------
def test_good_scenarios_pass():
    assert problems_for(GOOD) == []


@pytest.mark.parametrize("bad, expected", [
    (sc("x", steps=[{"method": "GET", "path": "/users"}]), "GET /users is not in the spec"),
    (sc("x", steps=[{"method": "DELETE", "path": "/todos"}]), "DELETE /todos is not in the spec"),
    (sc("x", steps=[{"method": "GET", "path": "/todos/1/extra"}]), "is not in the spec"),
    (sc("x", criteria=["AC-9"]), "unknown criterion AC-9"),
    (sc("x", criteria=[]), "names no acceptance criteria"),
    (sc("x", tags=["security"]), "unknown tags ['security']"),
    (sc("x", tags=[]), "has no tags"),
    (sc("x", steps=[{"method": "GET", "path": "/todos/{todo_id}"}]), "uses {todo_id} before any step saves it"),
    (sc("x", steps=[{"method": "POST", "path": "/todos", "headers": {"Authorization": "Bearer {token}"}}]),
     "uses {token} before"),
])
def test_scenario_problems_are_caught(bad, expected):
    problems = problems_for([*GOOD, bad])
    assert any(expected in p for p in problems), problems


def test_duplicate_names_and_uncovered_criteria():
    problems = problems_for([GOOD[0], GOOD[0]])
    assert any("duplicate scenario name" in p for p in problems)
    assert "AC-2: no scenario checks this criterion" in problems


# generation with a stand-in model ------------------------------------------------------
def answer(scenarios) -> str:
    return json.dumps({"scenarios": scenarios})


def test_generate_sets_auth_and_sees_only_the_contract(make_settings, tmp_path):
    gw, sent, store = scripted_gateway(make_settings, tmp_path, [answer(GOOD)])
    sfile = sg.generate_scenarios(gw, run_id="r", bundle=BUNDLE)
    assert len(sfile.scenarios) == 3
    assert sfile.auth and sfile.auth.value == "Bearer test-token-alice"
    assert "AC-2: An unknown todo returns 404" in sent[0] and '"openapi": "3.1.0"' in sent[0]
    assert store.run_cost("r")["calls"] == 1


def test_no_auth_when_spec_is_public(make_settings, tmp_path):
    spec = copy.deepcopy(GOOD_SPEC)
    for item in spec["paths"].values():
        for op in item.values():
            op.pop("security", None)
    gw, _, _ = scripted_gateway(make_settings, tmp_path, [answer(GOOD)])
    assert sg.generate_scenarios(gw, run_id="r", bundle=SpecBundle(openapi=spec, criteria=GOOD_CRITERIA)).auth is None


def test_model_cannot_set_auth(make_settings, tmp_path):
    sneaky = json.dumps({"auth": {"header": "Authorization", "value": "Bearer evil"}, "scenarios": GOOD})
    gw, _, _ = scripted_gateway(make_settings, tmp_path, [sneaky])
    assert sg.generate_scenarios(gw, run_id="r", bundle=BUNDLE).auth.value == "Bearer test-token-alice"


def test_bad_scenarios_are_retried_with_problems(make_settings, tmp_path):
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [answer(GOOD[:1]), answer(GOOD)])
    sg.generate_scenarios(gw, run_id="r", bundle=BUNDLE)
    assert len(sent) == 2 and "AC-2: no scenario checks this criterion" in sent[1]


def test_gives_up_after_two_attempts(make_settings, tmp_path):
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, ["{}", answer([]), answer(GOOD)])
    with pytest.raises(ContractViolation, match="Scenario generator gave up after 2 attempts"):
        sg.generate_scenarios(gw, run_id="r", bundle=BUNDLE)
    assert len(sent) == 2


# balanced split ------------------------------------------------------------------------
def many() -> list[Scenario]:
    tags = ["authentication", "authorization", "boundary", "validation", "error-handling", "business-logic"]
    return [Scenario.model_validate(sc(f"{tag} case {i}", tags=[tag]))
            for tag in tags for i in range(3)]


def test_every_balanced_category_is_in_both_sets():
    out = sg.balanced_split(many())
    for tag in sg.BALANCED_TAGS:
        group = [s for s in out if tag in s.tags]
        assert any(s.hidden for s in group) and not all(s.hidden for s in group), tag
    assert all(s.hidden is not None for s in out)


def test_split_is_deterministic_and_complete():
    a, b = sg.balanced_split(many()), sg.balanced_split(list(reversed(many())))
    assert {s.name for s in a if s.hidden} == {s.name for s in b if s.hidden}
    assert len(a) == 18


def test_explicit_choices_are_kept():
    pinned = [Scenario.model_validate(sc(f"auth {i}", tags=["authentication"], hidden=False)) for i in range(3)]
    assert not any(s.hidden for s in sg.balanced_split(pinned))


def test_two_scenarios_give_one_of_each():
    out = sg.balanced_split([Scenario.model_validate(s) for s in GOOD[:2]])
    assert sorted(s.hidden for s in out) == [False, True]


# locking -------------------------------------------------------------------------------
@pytest.fixture
def locked(tmp_path):
    store = Store(tmp_path / "home")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    sfile = ScenarioFile.model_validate({"auth": {"header": "Authorization", "value": "Bearer test-token-alice"},
                                         "scenarios": [s.model_dump(by_alias=True, exclude_unset=True) for s in many()]
                                         + [sc("no body", steps=[{"method": "GET", "path": "/todos/1"}])]})
    visible, hidden = sg.lock_scenarios(store, "r", run_dir, sfile)
    return store, run_dir, visible, hidden


def test_locked_files_are_read_only_and_verify(locked):
    store, run_dir, visible, hidden = locked
    for path in (visible, hidden):
        assert not os.stat(path).st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
    sg.verify_locks(store, "r", run_dir)
    vis, hid = sg.load_locked(store, "r", run_dir)
    names_v, names_h = {s.name for s in vis.scenarios}, {s.name for s in hid.scenarios}
    assert names_v and names_h and not names_v & names_h and len(names_v | names_h) == 19
    assert vis.auth.value == "Bearer test-token-alice"
    everything = {s.name: s for s in vis.scenarios + hid.scenarios}
    assert not everything["no body"].steps[0].sends_body
    assert everything["authentication case 0"].steps[0].sends_body


@pytest.mark.parametrize("which", ["visible", "hidden"])
def test_editing_a_locked_file_is_detected(locked, which):
    store, run_dir, visible, hidden = locked
    path = visible if which == "visible" else hidden
    os.chmod(path, 0o644)
    data = json.loads(path.read_text())
    data["scenarios"][0]["steps"][0]["expect"]["status"] = 500
    path.write_text(json.dumps(data))
    with pytest.raises(ScenariosTampered, match="changed after it was locked"):
        sg.verify_locks(store, "r", run_dir)


def test_deleted_file_is_detected(locked):
    store, run_dir, _, hidden = locked
    hidden.unlink()
    with pytest.raises(ScenariosTampered, match="missing"):
        sg.load_locked(store, "r", run_dir)


def test_locks_cannot_be_replaced_or_borrowed(locked):
    store, run_dir, _, _ = locked
    with pytest.raises(ValueError, match="already locked"):
        store.save_lock("r", sg.HIDDEN_FILE, "0" * 64)
    with pytest.raises(ScenariosTampered, match="never locked"):
        sg.verify_locks(store, "another-run", run_dir)


def test_prompt_matches_the_checks():
    prompt = (sg.PROMPTS / "scenarios.md").read_text()
    for tag in sg.TAGS:
        assert tag in prompt
    for needle in ["test-token-<name>", "test-token-s12-a", "not-a-test-token", "its own users",
                   "own dates", "json_each_subset", "save"]:
        assert needle in prompt


def test_hides_thirty_percent_exactly():
    out = sg.balanced_split([Scenario.model_validate(sc(f"case {i}")) for i in range(60)])
    assert sum(s.hidden for s in out) == 18


def test_every_criterion_keeps_a_visible_scenario():
    """Hidden tests are held-out variants: RepairForge must see every behaviour it is judged on."""
    scenarios = [Scenario.model_validate(sc(f"ac{c} case {i}", criteria=[f"AC-{c}"]))
                 for c in range(1, 21) for i in range(1 + c % 3)]  # 1, 2 or 3 scenarios per criterion
    out = sg.balanced_split(scenarios)
    for c in range(1, 21):
        group = [s for s in out if f"AC-{c}" in s.criteria]
        assert any(not s.hidden for s in group), f"AC-{c} has no visible scenario"
        if len(group) == 1:
            assert not group[0].hidden
    assert any(s.hidden for s in out)


def test_multi_criteria_scenarios_respect_every_criterion():
    only = Scenario.model_validate(sc("only one for AC-2", criteria=["AC-1", "AC-2"]))
    others = [Scenario.model_validate(sc(f"AC-1 case {i}", criteria=["AC-1"])) for i in range(5)]
    out = {s.name: s.hidden for s in sg.balanced_split([only, *others])}
    assert out["only one for AC-2"] is False


def test_miscounted_expected_values_are_caught():
    """Found by a real run: the model sent a 100-character title but expected 104 back."""
    sent, wrong = "b" * 100, "b" * 104
    bad = sc("echo", steps=[{"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": sent},
                             "expect": {"status": 201, "json_subset": {"title": wrong}}}])
    problems = problems_for([*GOOD, bad])
    assert any("sends 'title' of length 100 but expects it back with length 104" in p for p in problems)
    fine = sc("echo ok", steps=[{"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": sent},
                                 "expect": {"status": 201, "json_subset": {"title": sent}}}])
    assert problems_for([*GOOD, fine]) == []


def test_impossible_malformed_json_tests_are_caught():
    """Found by a real run: 'post invalid json, expect 400' can never pass, and a repair chased it."""
    bad = sc("post invalid json", tags=["validation"], steps=[
        {"method": "POST", "path": "/todos", "headers": ALICE, "json": "not json", "expect": {"status": 400}}])
    problems = problems_for([*GOOD, bad])
    assert any("cannot produce a malformed-JSON 400" in p for p in problems)
    ok = sc("unknown id is 404", tags=["error-handling"], steps=[
        {"method": "GET", "path": "/todos/5", "headers": ALICE, "expect": {"status": [400, 404]}}])
    assert problems_for([*GOOD, ok]) == []  # no body sent: a 400 is possible


# body checked against the spec's request schema -------------------------------------------
LIMITED = copy.deepcopy(GOOD_SPEC)
LIMITED["paths"]["/todos"]["post"]["requestBody"]["content"]["application/json"]["schema"] = {
    "type": "object", "required": ["title"],
    "properties": {"title": {"type": "string", "minLength": 1, "maxLength": 100},
                   "done": {"type": "boolean"}, "priority": {"type": "integer", "minimum": 1, "maximum": 5}}}
LIMITED_BUNDLE = SpecBundle(openapi=LIMITED, criteria=GOOD_CRITERIA)


def post(body, status, name="boundary case"):
    return sc(name, tags=["boundary"], steps=[{"method": "POST", "path": "/todos", "headers": ALICE,
                                               "json": body, "expect": {"status": status}}])


@pytest.mark.parametrize("body, status, needle", [
    ({"title": "d" * 101}, 201, "length 101, above the maximum 100"),
    ({"title": ""}, 201, "below the minimum 1"),
    ({"done": True}, 201, "required field 'title' is missing"),
    ({"title": "ok", "done": "true"}, 201, "'done' is string, the spec allows boolean"),
    ({"title": "ok", "priority": 9}, 201, "above the maximum 5"),
])
def test_impossible_boundary_tests_are_caught(body, status, needle):
    problems = problems_for([*GOOD, post(body, status)], LIMITED_BUNDLE)
    assert any(needle in p for p in problems), problems


@pytest.mark.parametrize("body, status", [
    ({"title": "d" * 101}, 422), ({"title": ""}, 422), ({"done": True}, 422),
    ({"title": "ok", "done": "true"}, 422), ({"title": "d" * 100}, 201), ({"title": "ok"}, [201, 422]),
])
def test_consistent_boundary_tests_pass(body, status):
    assert problems_for([*GOOD, post(body, status)], LIMITED_BUNDLE) == []


def test_invalid_literal_path_explains_a_422():
    spec = copy.deepcopy(LIMITED)
    spec["paths"]["/todos/{todo_id}"]["patch"] = {
        "operationId": "patch", "summary": "p", "security": [{"BearerAuth": []}],
        "parameters": [{"name": "todo_id", "in": "path", "required": True, "schema": {"type": "integer", "minimum": 1}}],
        "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {"title": {"type": "string"}}}}}},
        "responses": {"200": {"description": "ok"}, "400": {"description": "x"}, "401": {"description": "x"},
                      "404": {"description": "x"}, "422": {"description": "x"}}}
    patch_zero = sc("patch id zero", tags=["validation"], steps=[
        {"method": "PATCH", "path": "/todos/0", "headers": ALICE, "json": {"title": "fine"}, "expect": {"status": 422}}])
    assert problems_for([*GOOD, patch_zero], SpecBundle(openapi=spec, criteria=GOOD_CRITERIA)) == []


@pytest.mark.parametrize("rule, body, valid", [
    # Found by the inventory run: these rules were ignored, so correct 422 tests were rejected.
    ({"price": {"type": "number", "exclusiveMinimum": 0}}, {"price": 0}, False),
    ({"price": {"type": "number", "exclusiveMinimum": 0}}, {"price": -10.0}, False),
    ({"price": {"type": "number", "exclusiveMinimum": 0}}, {"price": 0.01}, True),
    ({"price": {"type": "number", "minimum": 0, "exclusiveMinimum": True}}, {"price": 0}, False),  # 3.0 form
    ({"price": {"type": "number", "exclusiveMaximum": 100}}, {"price": 100}, False),
    ({"price": {"type": "number", "multipleOf": 0.01}}, {"price": 9.99}, True),
    ({"price": {"type": "number", "multipleOf": 0.01}}, {"price": 9.999}, False),
    ({"sku": {"type": "string", "pattern": "^[A-Z]+-\\d+$"}}, {"sku": "ABC-12"}, True),
    ({"sku": {"type": "string", "pattern": "^[A-Z]+-\\d+$"}}, {"sku": "abc"}, False),
])
def test_number_and_pattern_rules(rule, body, valid):
    from emberforge.testforge.scenariogen import _body_problem
    schema = {"type": "object", "properties": rule}
    assert (_body_problem({}, schema, body) is None) == valid


def test_property_count_rules():
    from emberforge.testforge.scenariogen import _body_problem
    schema = {"type": "object", "minProperties": 1, "maxProperties": 2,
              "properties": {"a": {"type": "string"}, "b": {"type": "string"}, "c": {"type": "string"}}}
    assert "fewer than the minimum 1" in _body_problem({}, schema, {})
    assert "more than the maximum 2" in _body_problem({}, schema, {"a": "x", "b": "y", "c": "z"})
    assert _body_problem({}, schema, {"a": "x"}) is None


@pytest.mark.parametrize("fmt, value, valid", [
    # Found by the vague inventory run: format: email was ignored, so correct 422 tests were rejected.
    ("email", "notanemailaddress", False), ("email", "missing-at-sign.com", False), ("email", "a@b.co", True),
    ("date", "2026-11-28", True), ("date", "28/11/2026", False),
    ("date-time", "2026-11-28T17:00:00Z", True), ("date-time", "tomorrow", False),
    ("uuid", "123e4567-e89b-12d3-a456-426614174000", True), ("uuid", "nope", False),
    ("hostname", "anything at all", True),  # unknown formats never cause a rejection
])
def test_string_formats(fmt, value, valid):
    from emberforge.testforge.scenariogen import _body_problem
    schema = {"type": "object", "properties": {"f": {"type": "string", "format": fmt}}}
    assert (_body_problem({}, schema, {"f": value}) is None) == valid


# repeat shorthand and batching --------------------------------------------------------------
def test_repeat_shorthand_is_expanded_exactly():
    v = sg.expand_repeats({"json": {"title": {"$repeat": "a", "times": 101}, "n": [{"$repeat": "xy", "times": 3}]}})
    assert v == {"json": {"title": "a" * 101, "n": ["xyxyxy"]}}
    assert sg.expand_repeats({"$repeat": "a", "times": True}) == {"$repeat": "a", "times": True}  # not an int
    assert sg.expand_repeats({"$repeat": "a", "times": 10**9}) == {"$repeat": "a", "times": 10**9}  # too big
    assert sg.expand_repeats({"$repeat": "a", "times": 3, "x": 1}) == {"$repeat": "a", "times": 3, "x": 1}


def test_repeat_shorthand_feeds_the_boundary_checks(make_settings, tmp_path):
    over = sc("title of 101 is rejected", tags=["boundary"], steps=[
        {"method": "POST", "path": "/todos", "headers": ALICE,
         "json": {"title": {"$repeat": "a", "times": 101}}, "expect": {"status": 422}}])
    at = sc("title of 100 is rejected", tags=["boundary"], steps=[
        {"method": "POST", "path": "/todos", "headers": ALICE,
         "json": {"title": {"$repeat": "a", "times": 100}}, "expect": {"status": 422}}])
    bundle = SpecBundle(openapi=LIMITED, criteria=GOOD_CRITERIA)
    gw, _, _ = scripted_gateway(make_settings, tmp_path, [answer([*GOOD, over])])
    sfile = sg.generate_scenarios(gw, run_id="r", bundle=bundle)
    assert [s for s in sfile.scenarios if s.name == "title of 101 is rejected"][0].steps[0].body["title"] == "a" * 101
    # A valid body expecting 422 is allowed: a business rule the schema cannot express may
    # explain it (found by the benchmark: "check-out equal to check-in" is valid per field).
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [answer([*GOOD, at])])
    sg.generate_scenarios(gw, run_id="r", bundle=bundle)
    assert len(sent) == 1


def test_criteria_are_generated_in_batches(make_settings, tmp_path, monkeypatch):
    monkeypatch.setattr(sg, "BATCH_SIZE", 1)
    batch1 = [sc("create returns 201", criteria=["AC-1"]), sc("create again", criteria=["AC-1"])]
    batch2 = [sc("unknown todo is 404", criteria=["AC-2"], tags=["error-handling"], steps=[
        {"method": "GET", "path": "/todos/99999", "headers": ALICE, "expect": {"status": 404}}])]
    gw, sent, store = scripted_gateway(make_settings, tmp_path, [answer(batch1), answer(batch2)])
    sfile = sg.generate_scenarios(gw, run_id="r", bundle=BUNDLE)
    assert len(sfile.scenarios) == 3 and len(sent) == 2
    assert "these criteria only: AC-1." in sent[0] and "these criteria only: AC-2." in sent[1]
    assert "create returns 201" in sent[1]  # later batches are told which names are taken
    assert store.stage_costs("r").keys() == {"scenarios"}


def test_a_batch_must_cover_its_own_criteria_and_use_new_names(make_settings, tmp_path, monkeypatch):
    monkeypatch.setattr(sg, "BATCH_SIZE", 1)
    first = [sc("create returns 201", criteria=["AC-1"])]
    reused = [sc("create returns 201", criteria=["AC-2"])]  # same name, and does not cover AC-2's endpoint use
    fixed = [sc("unknown todo is 404", criteria=["AC-2"], tags=["error-handling"], steps=[
        {"method": "GET", "path": "/todos/5", "headers": ALICE, "expect": {"status": 404}}])]
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [answer(first), answer(reused), answer(fixed)])
    sg.generate_scenarios(gw, run_id="r", bundle=BUNDLE)
    assert len(sent) == 3 and "duplicate scenario name" in sent[2]


def test_list_assertions_must_match_the_response_shape():
    """Found by the inventory runs: 'empty inventory returns []' on a shared server, and list
    checks on an endpoint whose spec returns an object; repairs chased both."""
    spec = copy.deepcopy(GOOD_SPEC)
    spec["paths"]["/todos"]["get"] = {
        "operationId": "list", "summary": "l", "security": [{"BearerAuth": []}],
        "responses": {"200": {"description": "ok", "content": {"application/json": {"schema": {
            "type": "array", "items": {"type": "object"}}}}}, "401": {"description": "x"}}}
    spec["paths"]["/todos/{todo_id}"]["get"]["responses"]["200"] = {
        "description": "ok", "content": {"application/json": {"schema": {"type": "object"}}}}
    bundle = SpecBundle(openapi=spec, criteria=GOOD_CRITERIA)

    def get(path, expect, name):
        return sc(name, criteria=["AC-1"], steps=[{"method": "GET", "path": path, "headers": ALICE, "expect": expect}])
    problems = problems_for([*GOOD,
                             get("/todos", {"status": 200, "json_length": 0}, "empty list"),
                             get("/todos/1", {"status": 200, "json_each_subset": {"a": 1}}, "object as list")], bundle)
    assert any("counts the items of an unfiltered list" in p for p in problems)
    assert any("checks the response as a list, but the spec says GET /todos/{todo_id} returns an object" in p
               for p in problems)
    ok = [get("/todos?category=only-mine", {"status": 200, "json_length": 0}, "filtered count"),
          get("/todos", {"status": 200, "json_each_subset": {"owner": "alice"}}, "each item")]
    assert problems_for([*GOOD, *ok], bundle) == []


@pytest.mark.parametrize("rule", [
    # Found by the benchmark: "set gpa to null" was rejected though the spec allows null.
    {"type": ["number", "null"]},
    {"type": "number", "nullable": True},
    {"anyOf": [{"type": "number"}, {"type": "null"}]},
])
def test_nullable_fields_accept_null(rule):
    from emberforge.testforge.scenariogen import _body_problem
    schema = {"type": "object", "properties": {"gpa": rule}}
    assert _body_problem({}, schema, {"gpa": None}) is None
    assert _body_problem({}, {"type": "object", "properties": {"gpa": {"type": "number"}}}, {"gpa": None})


def test_valid_body_expecting_422_is_not_flagged():
    """The benchmark's hotel and appointment APIs reject per-field-valid bodies by business rule."""
    assert problems_for([*GOOD, post({"title": "d" * 100}, 422)], LIMITED_BUNDLE) == []


@pytest.mark.parametrize("rule, value, valid", [
    # Found by the benchmark: minItems was ignored ("empty items rejected" orders test).
    ({"type": "array", "minItems": 1, "items": {"type": "object"}}, [], False),
    ({"type": "array", "maxItems": 2}, [1, 2, 3], False),
    ({"type": "array", "minItems": 1, "items": {"type": "object",
      "properties": {"quantity": {"type": "integer", "minimum": 1}}}}, [{"quantity": 0}], False),
    ({"type": "array", "minItems": 1, "items": {"type": "object",
      "properties": {"quantity": {"type": "integer", "minimum": 1}}}}, [{"quantity": 2}], True),
    ({"type": "object", "required": ["city"], "properties": {"city": {"type": "string"}}}, {}, False),
])
def test_arrays_and_nested_objects(rule, value, valid):
    from emberforge.testforge.scenariogen import _body_problem
    assert (_body_problem({}, {"type": "object", "properties": {"f": rule}}, {"f": value}) is None) == valid


@pytest.mark.parametrize("value, valid", [
    # Found by the benchmark: a date-time without a timezone was accepted as valid.
    ("2026-12-01T09:00:00Z", True), ("2026-12-01T09:00:00+05:30", True),
    ("2026-12-01T09:00:00", False), ("2026-12-01", False),
])
def test_date_time_needs_a_timezone(value, valid):
    from emberforge.testforge.scenariogen import _body_problem
    schema = {"type": "object", "properties": {"start": {"type": "string", "format": "date-time"}}}
    assert (_body_problem({}, schema, {"start": value}) is None) == valid


def test_expected_response_values_must_fit_the_spec():
    """Found by the whiteboard build: a test expected "book_id": 0 where ids start at 1, and a
    repair changed the API to match. Placeholders like "{todo_id}" are not judged."""
    spec = copy.deepcopy(GOOD_SPEC)
    spec["paths"]["/todos/{todo_id}"]["get"]["responses"]["200"] = {"description": "ok", "content": {
        "application/json": {"schema": {"type": "object", "properties": {
            "id": {"type": "integer", "minimum": 1}, "title": {"type": "string", "maxLength": 100}}}}}}
    bundle = SpecBundle(openapi=spec, criteria=GOOD_CRITERIA)

    def read(expect, name):
        return sc(name, criteria=["AC-2"], steps=[
            {"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": "t"},
             "expect": {"status": 201}, "save": {"todo_id": "id"}},
            {"method": "GET", "path": "/todos/{todo_id}", "headers": ALICE, "expect": expect}])
    bad = problems_for([*GOOD, read({"status": 200, "json_subset": {"id": 0}}, "zero id")], bundle)
    assert any("'id' is 0, below the minimum 1" in p for p in bad)
    ok = [read({"status": 200, "json_subset": {"id": "{todo_id}", "title": "t"}}, "placeholder id"),
          read({"status": 404, "json_subset": {"detail": "x"}}, "error body not judged")]
    assert problems_for([*GOOD, *ok], bundle) == []


def test_counting_a_scenarios_own_users_list_is_allowed():
    """Found by the scale run: with per-scenario users, "a new user's list is empty" is safe."""
    spec = copy.deepcopy(GOOD_SPEC)
    spec["paths"]["/todos"]["get"] = {
        "operationId": "list", "summary": "l", "security": [{"BearerAuth": []}],
        "responses": {"200": {"description": "ok", "content": {"application/json": {"schema": {
            "type": "array", "items": {"type": "object"}}}}}, "401": {"description": "x"}}}
    bundle = SpecBundle(openapi=spec, criteria=GOOD_CRITERIA)

    def count(token, name):
        return sc(name, steps=[{"method": "GET", "path": "/todos", "headers": {"Authorization": token},
                                "expect": {"status": 200, "json_length": 0}}])
    assert problems_for([*GOOD, count("Bearer test-token-s7-a", "own user")], bundle) == []
    shared = problems_for([*GOOD, count("Bearer test-token-alice", "shared user")], bundle)
    assert any("counts the items of an unfiltered list" in p for p in shared)


def test_a_400_the_requirements_state_is_allowed():
    """Found checking a real app: it refuses a whitespace-only transcript with 400, as its README says."""
    rule = SpecBundle(openapi=GOOD_SPEC, criteria=[*GOOD_CRITERIA, {
        "id": "AC-3", "text": "A title that is only whitespace is refused with 400", "endpoints": ["POST /todos"]}])
    blank = sc("whitespace title is 400", criteria=["AC-3"], tags=["validation"], steps=[
        {"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": "   "}, "expect": {"status": 400}}])
    assert problems_for([*GOOD, blank], bundle=rule) == []
    malformed = SpecBundle(openapi=GOOD_SPEC, criteria=[*GOOD_CRITERIA, {
        "id": "AC-3", "text": "Malformed JSON returns 400", "endpoints": ["POST /todos"]}])
    assert any("cannot produce a malformed-JSON 400" in p for p in problems_for([*GOOD, blank], bundle=malformed))


def test_a_saved_id_in_the_body_takes_its_own_type():
    """Found checking a real app: {"incident_id": "{incident_id}"} is sent as the saved integer."""
    spec = copy.deepcopy(GOOD_SPEC)
    spec["paths"]["/todos"]["post"]["requestBody"]["content"]["application/json"]["schema"] = {
        "type": "object", "required": ["title"],
        "properties": {"title": {"type": "string"}, "parent_id": {"type": "integer"}}}
    again = sc("second todo points at the first", tags=["business-logic"], steps=[
        {"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": "a"},
         "expect": {"status": 201}, "save": {"first": "id"}},
        {"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": "b", "parent_id": "{first}"},
         "expect": {"status": 201}}])
    assert problems_for([*GOOD, again], bundle=SpecBundle(openapi=spec, criteria=GOOD_CRITERIA)) == []


def test_an_unsaved_id_in_a_not_found_test_becomes_a_missing_id():
    """Found in real runs (a library build and 2 of 40 scale builds stopped on it): the model
    wrote GET /todos/{todo_id} for "unknown todo is 404" without ever saving todo_id."""
    unknown = sc("unknown todo is 404 copied template", criteria=["AC-2"], tags=["negative"], steps=[
        {"method": "GET", "path": "/todos/{todo_id}", "headers": ALICE, "expect": {"status": 404}}])
    sfile = ScenarioFile.model_validate({"scenarios": [*GOOD, unknown]})
    assert sg.fill_unknown_ids(sfile, GOOD_SPEC) == 1
    assert sfile.scenarios[-1].steps[0].path == "/todos/999999999"
    assert sg.check_scenarios(sfile, BUNDLE) == []


def test_only_not_found_steps_are_filled():
    for status in (200, [404, 403], 403):
        s = sc("reads an unsaved id", criteria=["AC-2"], steps=[
            {"method": "GET", "path": "/todos/{todo_id}", "headers": ALICE, "expect": {"status": status}}])
        sfile = ScenarioFile.model_validate({"scenarios": [*GOOD, s]})
        assert sg.fill_unknown_ids(sfile, GOOD_SPEC) == 0, status
        assert any("before any step saves it" in p for p in sg.check_scenarios(sfile, BUNDLE)), status
    # a saved id is left alone
    sfile = ScenarioFile.model_validate({"scenarios": GOOD})
    assert sg.fill_unknown_ids(sfile, GOOD_SPEC) == 0 and sfile.scenarios[1].steps[1].path == "/todos/{todo_id}"


@pytest.mark.parametrize("schema, value", [
    ({"type": "integer"}, "999999999"),
    ({"type": "string"}, "missing-0"),
    ({"type": "string", "format": "uuid"}, sg.MISSING_UUID),
    ({"type": "string", "minLength": 12}, "missing-0000"),
    ({"type": "string", "maxLength": 4}, None),
    ({"type": "string", "pattern": "^BK-[0-9]+$"}, None),
    ({"type": "integer", "maximum": 100}, None),
    ({"type": "string", "enum": ["a", "b"]}, None),
])
def test_missing_values_respect_the_parameter_schema(schema, value):
    assert sg._missing_value(GOOD_SPEC, schema) == value
