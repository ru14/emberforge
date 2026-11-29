"""`emberforge build` end to end with a stand-in model (local sandbox: the code is ours)."""
import importlib.util
import json
from pathlib import Path

import pytest

from emberforge.build import build
from emberforge.config import Settings
from emberforge.gateway import Gateway
from emberforge.testforge.scenariogen import _route_patterns
from test_loop import SAMPLE, fixed_source

ROOT = Path(__file__).resolve().parents[1]
BUGGY = (SAMPLE / "app" / "main.py").read_text()

# Group the sample's scenarios into acceptance criteria (two or more scenarios each, so the
# hidden split can hold some back while every criterion keeps a visible scenario).
GROUPS = {
    "AC-1": ("Creating a todo", ["create todo returns it with defaults", "empty title is rejected",
                                 "title of 101 characters is rejected", "invalid token is rejected"]),
    "AC-2": ("Reading a todo", ["created todo can be read back", "unknown todo returns 404"]),
    "AC-3": ("Listing todos", ["list shows only my todos", "missing token is rejected"]),
    "AC-4": ("Updating a todo", ["mark todo done", "cannot update someone else's todo"]),
    "AC-5": ("Deleting a todo", ["cannot delete someone else's todo", "deleted todo is gone"]),
}


def _openapi(source: str, tmp_path: Path) -> dict:
    path = tmp_path / "fixed_for_spec.py"
    path.write_text(source)
    s = importlib.util.spec_from_file_location("fixed_for_spec", path)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m.app.openapi()


def stand_in_answers(tmp_path: Path) -> dict:
    spec = _openapi(fixed_source(), tmp_path)
    routes = _route_patterns(spec)
    scenarios = json.loads((SAMPLE / "scenarios.json").read_text())["scenarios"]
    by_name = {s["name"]: s for s in scenarios}
    criteria, tagged = [], []
    for ac, (text, names) in GROUPS.items():
        endpoints = set()
        for n in names:
            for step in by_name[n]["steps"]:
                path = step["path"].split("?")[0]
                endpoints |= {f"{m} {p}" for m, rx, p in routes if m == step["method"] and rx.match(path)}
            tagged.append({**by_name[n], "criteria": [ac]})
        criteria.append({"id": ac, "text": text, "endpoints": sorted(endpoints)})
    return {
        "spec": {"openapi": spec, "criteria": criteria},
        "scenarios": {"scenarios": tagged},
        "code": {"main_py": BUGGY, "notes": "first draft"},
        "repair": {"explanation": "Use owned() for reads and deletes.",
                   "files": [{"path": "main.py", "content": fixed_source()}]},
    }


def run_build(tmp_path, monkeypatch, answers):
    stages = []

    def fake_chat_json(self, **kw):
        stage = kw["stage"].rsplit("-", 1)[0].split(".", 1)[0]
        stages.append(kw["stage"])
        answer = answers[stage]
        return answer(kw) if callable(answer) else answer
    monkeypatch.setattr(Gateway, "chat_json", fake_chat_json)
    monkeypatch.setattr(Gateway, "chat_yaml", fake_chat_json)  # the spec stage asks for YAML
    reqs = tmp_path / "requirements.md"
    reqs.write_text((ROOT / "examples" / "requirements" / "todo.md").read_text())
    s = Settings(api_base="x", api_key="x", model="x", price_in_per_mtok=1, price_out_per_mtok=1,
                 budget_usd=10, home=tmp_path / "home")
    return build(reqs, settings=s, sandbox="local", max_rounds=2, max_examples=5, log=lambda m: None), stages


def test_build_from_requirements_to_verified(tmp_path, monkeypatch):
    report, stages = run_build(tmp_path, monkeypatch, stand_in_answers(tmp_path))
    assert report.status == "verified", report.model_dump_json(include={"reasons", "failing_tests", "notes"}, indent=1)
    assert stages == ["spec-1", "scenarios-1", "code-1", "repair-1"]  # criteria came with the spec
    assert report.contract_checked and report.repair_rounds_used == 1 and report.hidden.total >= 3
    assert "The locked scenario files were unchanged." in report.reasons
    run_dir = tmp_path / "home" / "runs" / report.run_id
    for name in ("requirements.md", "spec.yaml", "criteria.json", "scenarios.visible.json",
                 "scenarios.hidden.json", "report.md", "report.json"):
        assert (run_dir / name).exists(), name
    assert (run_dir / "report.html").exists()
    q = report.quality
    assert q.code_before and q.code_after and q.code_before.lines > 0
    assert q.tests.endpoints == 6 and q.tests.criteria_covered == 5
    final = Path(report.final_app)
    assert final == run_dir / "final" and (final / "main.py").read_text() == fixed_source()
    assert (final / "Dockerfile").exists()


def test_build_that_never_gets_a_valid_spec_stops_cleanly(tmp_path, monkeypatch):
    answers = stand_in_answers(tmp_path)
    answers["spec"] = {"openapi": {"openapi": "3.1.0"}, "criteria": []}
    report, stages = run_build(tmp_path, monkeypatch, answers)
    assert report.status == "failing" and report.failed_stage == "spec"
    assert stages == ["spec-1", "spec-2"]  # one retry, then stop: no scenarios, no code
    run_dir = tmp_path / "home" / "runs" / report.run_id
    assert "stopped at the spec stage" in (run_dir / "report.md").read_text()


def test_tampering_with_locked_hidden_tests_fails_the_build(tmp_path, monkeypatch):
    answers = stand_in_answers(tmp_path)
    good_repair = answers["repair"]

    def repair_and_tamper(kw):
        # Simulates anything that edits the locked hidden file while the build is running.
        run_dir = next((tmp_path / "home" / "runs").iterdir())
        hidden = run_dir / "scenarios.hidden.json"
        hidden.chmod(0o644)
        hidden.write_text(hidden.read_text().replace('"status": 4', '"status": 2'))
        return good_repair
    report, _ = run_build(tmp_path, monkeypatch, {**answers, "repair": repair_and_tamper})
    assert report.status == "failing"
    assert any("changed after they were locked" in r for r in report.reasons)
    assert report.hidden.total == 0  # hidden validation never ran
