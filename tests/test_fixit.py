import json
from pathlib import Path

import yaml

from emberforge import fixit
from emberforge.schemas import Scenario
from test_specforge import GOOD_CRITERIA, GOOD_SPEC, scripted_gateway

ALICE = {"Authorization": "Bearer test-token-alice"}


def make_run(tmp_path: Path, *, survivors=True, gaps=("POST /todos: no scenario tests a boundary value",)):
    run = tmp_path / "run"
    (run / "final").mkdir(parents=True)
    (run / "spec.yaml").write_text(yaml.safe_dump(GOOD_SPEC))
    (run / "criteria.json").write_text(json.dumps(GOOD_CRITERIA))
    sc = {"name": "existing", "criteria": ["AC-1"], "tags": ["functional"],
          "steps": [{"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": "t"}, "expect": {"status": 201}}]}
    for f in ("scenarios.visible.json", "scenarios.hidden.json"):
        (run / f).write_text(json.dumps({"scenarios": [sc] if "visible" in f else []}))
    (run / "report.json").write_text(json.dumps({"quality": {"tests": {"gaps": list(gaps)}}}))
    if survivors:
        (run / "mutation").mkdir()
        (run / "mutation" / "mutant-01").mkdir()
        (run / "mutation" / "mutant-02").mkdir()
        (run / "mutation.json").write_text(json.dumps({"results": [
            {"outcome": "survived", "line": 10, "description": "`max_length=100` -> 101", "diff": "-100\n+101"},
            {"outcome": "survived", "line": 20, "description": "remove a redundant check", "diff": "-raise\n+pass"}]}))
    return run


SUGGESTED = {"scenarios": [
    {"name": "suggested: title of 101 is rejected", "criteria": ["AC-1"], "tags": ["boundary"],
     "steps": [{"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": "x"}, "expect": {"status": 422}}]},
    {"name": "suggested: wrong one", "criteria": ["AC-1"], "tags": ["negative"],
     "steps": [{"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": "y"}, "expect": {"status": 201}}]},
    {"name": "existing", "criteria": ["AC-1"], "tags": ["functional"],  # reused name: refused by the checks
     "steps": [{"method": "POST", "path": "/todos", "headers": ALICE, "json": {"title": "t"}, "expect": {"status": 201}}]},
]}


def test_suggestions_are_judged_on_the_code_and_the_mutants(tmp_path, make_settings):
    run = make_run(tmp_path)
    fixed = {**SUGGESTED, "scenarios": SUGGESTED["scenarios"][:2]}
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [json.dumps(SUGGESTED), json.dumps(fixed)])

    def fake_run(app_dir, scenarios):
        if app_dir.name == "final":  # the real code: first passes, second fails
            return {"suggested: title of 101 is rejected": True, "suggested: wrong one": False}
        if app_dir.name == "mutant-01":  # the loosened limit: the first suggestion now fails there
            return {"suggested: title of 101 is rejected": False, "suggested: wrong one": False}
        return {"suggested: title of 101 is rejected": True, "suggested: wrong one": False}

    md = fixit.suggest(gw, run, fake_run, log=lambda m: None).read_text()
    assert "duplicate scenario name" in sent[1]  # the reused name was refused and retried
    assert "This app accepts only these logins" in sent[0] and "Bearer test-token-alice" in sent[0]
    assert "| title of 101 is rejected | passes (confirms untested behaviour) | line 10 |" in md
    assert "| wrong one | **fails: possible bug, review** | - |" in md  # failing on real code proves nothing
    assert "Surviving mutants now caught: 1 of 2 (lines 10)." in md
    assert json.loads((run / "suggested-scenarios.json").read_text())[0]["name"].startswith("suggested: ")
    assert json.loads((run / "scenarios.visible.json").read_text())["scenarios"][0]["name"] == "existing"  # locks untouched


def test_nothing_to_suggest(tmp_path, make_settings):
    run = make_run(tmp_path, survivors=False, gaps=())
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [])
    assert "Nothing to suggest" in fixit.suggest(gw, run, lambda a, s: {}, log=lambda m: None).read_text()
    assert sent == []


def test_working_logins():
    s = Scenario.model_validate({"name": "a", "steps": [
        {"method": "GET", "path": "/x", "headers": {"Authorization": "Bearer good"}, "expect": {"status": 200}},
        {"method": "GET", "path": "/x", "headers": {"Authorization": "Bearer bad"}, "expect": {"status": 401}}]})
    assert fixit.working_logins([s]) == ["Bearer good"]
