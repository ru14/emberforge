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
    for needle in ["test-token-alice", "test-token-bob", "test-token-invalid", "json_each_subset", "save"]:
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
    ({"title": "d" * 100}, 422, "every value it sends is valid"),        # the real miscount
    ({"title": "ok", "priority": 5}, 422, "every value it sends is valid"),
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
