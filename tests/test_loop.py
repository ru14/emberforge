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
    src = src.replace('ERRORS = {401:', 'ERRORS = {400: {"description": "Malformed body"},\n          401:')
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
