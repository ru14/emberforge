"""`emberforge check` on an existing app, with a stand-in model and the local sandbox."""
import json
from pathlib import Path

import pytest

from emberforge.config import Settings
from emberforge.existing import _users_instructions, check_existing, parse_tokens
from emberforge.gateway import Gateway
from test_build import GROUPS, stand_in_answers

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "todo_api"


def test_parse_tokens():
    assert parse_tokens(["alice=abc", "bob=Bearer xyz"]) == {"alice": "Bearer abc", "bob": "Bearer xyz"}
    for bad in (["alice"], ["=abc"], ["alice="]):
        with pytest.raises(ValueError):
            parse_tokens(bad)


def test_users_instructions():
    text = _users_instructions({"alice": "Bearer abc"})
    assert '"Authorization": "Bearer abc"' in text and "overrides the per-scenario users" in text
    assert "requirements describe" in _users_instructions({})


def test_check_finds_the_sample_bugs_and_leaves_the_folder_alone(tmp_path, monkeypatch):
    answers = stand_in_answers(tmp_path)
    crit = {"criteria": answers["spec"]["criteria"]}
    calls = []

    def fake(self, **kw):
        stage = kw["stage"].rsplit("-", 1)[0].split(".", 1)[0]
        calls.append((stage, kw["user"]))
        return crit if stage == "criteria" else answers[stage]
    monkeypatch.setattr(Gateway, "chat_json", fake)
    before = {p: p.read_bytes() for p in (SAMPLE / "app").rglob("*") if p.is_file()}
    s = Settings(api_base="x", api_key="x", model="x", price_in_per_mtok=1, price_out_per_mtok=1,
                 budget_usd=10, home=tmp_path / "home")
    report = check_existing(SAMPLE / "app", SAMPLE / "requirements.md", settings=s, sandbox="local",
                            tokens={"alice": "Bearer test-token-alice", "bob": "Bearer test-token-bob"},
                            max_examples=5, log=lambda m: None)

    assert [c[0] for c in calls] == ["criteria", "scenarios"]  # no spec writing, no code writing
    assert "OpenAPI contract (from the existing app)" in calls[0][1]
    assert '"Bearer test-token-alice"' in calls[1][1]  # the app's own logins reach the scenarios
    assert report.status == "failing"  # the sample's two deliberate bugs
    ids = {t.id for t in report.failing_tests}
    assert "unknown todo returns 404" in ids or "cannot delete someone else's todo" in ids
    after = {p: p.read_bytes() for p in (SAMPLE / "app").rglob("*") if p.is_file()}
    assert after == before  # the team's folder is untouched
    run_dir = tmp_path / "home" / "runs" / report.run_id
    assert (run_dir / "report.html").exists() and (run_dir / "scenarios.hidden.json").exists()


def test_check_needs_a_main_py(tmp_path):
    with pytest.raises(FileNotFoundError):
        check_existing(tmp_path, SAMPLE / "requirements.md", sandbox="local", log=lambda m: None)
