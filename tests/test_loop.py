"""End to end: sample API -> tests fail -> stand-in model returns a fix -> verified.

Runs the sample app as a local process (it is our own code), so no Docker or model
credits are needed.
"""
import json
from pathlib import Path

import pytest

from emberforge import orchestrator
from emberforge.config import Settings
from emberforge.gateway import Gateway

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "todo_api"


def fixed_source() -> str:
    src = (SAMPLE / "app" / "main.py").read_text()
    src = src.replace(
        '    todo = todos[todo_id]  # BUG 1: KeyError -> 500 instead of 404\n'
        '    if todo["owner"] != user:\n'
        '        raise HTTPException(403, "Not your todo")\n'
        '    return todo\n',
        '    return owned(todo_id, user)\n')
    src = src.replace(
        '    if todo_id not in todos:  # BUG 2: no ownership check\n'
        '        raise HTTPException(404, "Todo not found")\n',
        '    owned(todo_id, user)\n')
    assert "BUG" not in src.split('"""', 2)[2], "sample changed; update this test"
    return src


def test_repair_loop_reaches_verified(tmp_path, monkeypatch):
    seen_prompts = []

    def fake_chat_json(self, **kw):
        seen_prompts.append(kw["user"])
        return {"explanation": "Use owned() for reads and deletes; document 400.",
                "files": [{"path": "main.py", "content": fixed_source()}]}

    monkeypatch.setattr(Gateway, "chat_json", fake_chat_json)
    s = Settings(api_base="x", api_key="x", model="x", price_in_per_mtok=1, price_out_per_mtok=1,
                 budget_usd=10, home=tmp_path)
    report = orchestrator.run_project(SAMPLE, sandbox="local", max_rounds=2, max_examples=10,
                                      settings=s, log=lambda m: None)

    assert report.initial_visible_pass_rate < 1
    assert report.repair_rounds_used == 1
    assert report.status == "verified", report.model_dump_json(include={"failing_tests"}, indent=2)
    # The repair prompt never contains hidden scenarios.
    hidden = json.loads((tmp_path / "runs" / report.run_id / "split.json").read_text())["hidden"]
    assert hidden and not any(name in seen_prompts[0] for name in hidden)
    # The original sample is untouched; only the run's copy was repaired.
    assert "BUG 1" in (SAMPLE / "app" / "main.py").read_text()
    # The saved report round-trips as JSON with the computed metrics included.
    saved = json.loads((tmp_path / "runs" / report.run_id / "report.json").read_text())
    assert saved["status"] == "verified" and saved["repair_rounds_used"] == 1


# Rollback and contract checks in the real loop (local sandbox, stand-in model) --------------
import importlib.util
import shutil

import yaml


def _spec_of(source: str, tmp_path) -> dict:
    path = tmp_path / "spec_source.py"
    path.write_text(source)
    s = importlib.util.spec_from_file_location("spec_source", path)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m.app.openapi()


def _project(tmp_path, with_spec: bool) -> Path:
    project = tmp_path / "project"
    shutil.copytree(SAMPLE, project, ignore=shutil.ignore_patterns("__pycache__"))
    if with_spec:  # the locked contract: what the fixed app exposes
        (project / "spec.yaml").write_text(yaml.safe_dump(_spec_of(fixed_source(), tmp_path)))
    return project


def _run(tmp_path, project, answers):
    sent = []

    def fake_chat_json(self, **kw):
        sent.append(kw["user"])
        return {"explanation": f"attempt {len(sent)}", "files": [{"path": "main.py", "content": answers[len(sent) - 1]}]}
    import pytest as _pytest
    mp = _pytest.MonkeyPatch()
    mp.setattr(Gateway, "chat_json", fake_chat_json)
    try:
        s = Settings(api_base="x", api_key="x", model="x", price_in_per_mtok=1, price_out_per_mtok=1,
                     budget_usd=10, home=tmp_path / "home")
        report = orchestrator.run_project(project, sandbox="local", max_rounds=3, max_examples=5,
                                          settings=s, log=lambda m: None)
    finally:
        mp.undo()
    return report, sent


def test_a_repair_that_breaks_a_passing_test_is_rolled_back(tmp_path):
    # Attempt 1 fixes nothing and breaks the health check, which passed before: a net loss.
    # (A repair that breaks a test but fixes more is kept: see the net-gain test below.)
    breaks_health = (SAMPLE / "app" / "main.py").read_text().replace(
        '    return {"status": "ok"}', '    raise HTTPException(500, "broken")')
    assert "broken" in breaks_health
    report, sent = _run(tmp_path, _project(tmp_path, with_spec=False), [breaks_health, fixed_source()])

    assert report.status == "verified", report.model_dump_json(include={"reasons", "failing_tests"}, indent=1)
    assert [r.rolled_back for r in report.rounds] == [False, True, False]
    assert any("GET /health" in x for x in report.rounds[1].regressed)
    assert "was rolled back because it broke tests" in sent[1]  # the next repair is told why
    assert report.best_round == 2 and report.rollbacks == 1
    run_dir = tmp_path / "home" / "runs" / report.run_id
    assert "rolled back" in (run_dir / "report.md").read_text()


def test_a_repair_that_changes_the_contract_is_rolled_back(tmp_path):
    # Attempt 1 fixes both bugs but turns the integer id into a string.
    drifts = fixed_source().replace("    id: int\n", "    id: str\n").replace(
        'todo = {"id": next_id,', 'todo = {"id": str(next_id),')
    assert drifts != fixed_source()
    report, sent = _run(tmp_path, _project(tmp_path, with_spec=True), [drifts, fixed_source()])

    assert report.contract_checked and report.status == "verified", report.reasons
    assert report.rounds[1].rolled_back
    assert any("[contract]" in x for x in report.rounds[1].regressed)
    assert "field 'id' is string, the spec says integer" in sent[1]
    assert "The running API matches the locked spec." in report.reasons


def test_a_rejected_repair_is_retried_not_the_end(tmp_path):
    """Found by the benchmark: one patch that failed the code checks stopped all repairs."""
    forbidden = "import subprocess\n" + fixed_source()
    report, sent = _run(tmp_path, _project(tmp_path, with_spec=False), [forbidden, fixed_source()])
    assert report.status == "verified", report.notes
    assert any("attempt 1 was rejected before it was applied" in n for n in report.notes)
    assert "was rejected before it was applied" in sent[1] and "'subprocess' is not allowed" in sent[1]


def test_a_repair_that_breaks_start_up_is_rolled_back(tmp_path):
    """Found by the benchmark: a repaired app that crashed on start-up stopped the whole run."""
    crashes = fixed_source().replace('app = FastAPI(title="Todo API", version="1.0.0")',
                                     'app = FastAPI(title="Todo API", version="1.0.0")\nraise RuntimeError("boom on start-up")')
    assert crashes != fixed_source()
    report, sent = _run(tmp_path, _project(tmp_path, with_spec=False), [crashes, fixed_source()])
    assert report.status == "verified", report.notes
    assert report.rounds[1].rolled_back
    assert "the app no longer started" in sent[1] and "boom on start-up" in sent[1]


def test_a_first_draft_that_does_not_start_can_be_repaired(tmp_path):
    project = _project(tmp_path, with_spec=False)
    main = project / "app" / "main.py"
    main.write_text(main.read_text().replace('bearer = HTTPBearer', 'raise RuntimeError("draft crash")\nbearer = HTTPBearer'))
    report, sent = _run(tmp_path, project, [fixed_source()])
    assert report.rounds[0].passed == 0 and report.rounds[0].total == 1
    assert "the app starts" in sent[0] and "draft crash" in sent[0]
    assert report.status == "verified", report.notes


def test_a_repair_that_fixes_more_than_it_breaks_is_kept(tmp_path):
    """Found by the benchmark: a repair taking 42 to 75 passing was rolled back for breaking 4."""
    gain = fixed_source().replace('    return {"status": "ok"}', '    raise HTTPException(500, "broken")')
    report, sent = _run(tmp_path, _project(tmp_path, with_spec=False), [gain, fixed_source()])
    assert not report.rounds[1].rolled_back and report.rounds[1].regressed
    assert any("kept as a net gain" in n for n in report.notes)
    assert "passed before it and fail now" in sent[1] and "GET /health" in sent[1]
    assert report.status == "verified"
