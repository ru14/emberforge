"""The benchmark harness, with a stand-in model and the local sandbox (the code is ours)."""
import json
from pathlib import Path

from emberforge import bench
from emberforge.config import Settings
from emberforge.gateway import Gateway
from test_build import stand_in_answers
from test_loop import fixed_source

ROOT = Path(__file__).resolve().parents[1]


def _settings(tmp_path):
    return Settings(api_base="x", api_key="x", model="stand-in", price_in_per_mtok=1, price_out_per_mtok=1,
                    budget_usd=10, home=tmp_path / "home")


def _patch_model(monkeypatch, answers, stages):
    def fake(self, **kw):
        stage = kw["stage"].rsplit("-", 1)[0].split(".", 1)[0]
        stages.append(stage)
        # Record a token cost so the cost columns have something real to add up.
        self.store.record_call(kw["run_id"], kw["stage"], 100, 50, 0.001)
        return answers[stage]
    monkeypatch.setattr(Gateway, "chat_json", fake)
    monkeypatch.setattr(Gateway, "chat_yaml", fake)


def test_three_approaches_share_one_draft(tmp_path, monkeypatch):
    answers = stand_in_answers(tmp_path)
    answers["regenerate"] = {"main_py": fixed_source(), "notes": "rewrote it"}
    stages: list[str] = []
    _patch_model(monkeypatch, answers, stages)
    reqs = tmp_path / "todo.md"
    reqs.write_text((ROOT / "examples" / "requirements" / "todo.md").read_text())

    md = bench.run_bench([str(reqs)], out_dir=tmp_path / "out", settings=_settings(tmp_path), sandbox="local",
                         rounds=2, max_examples=5, log=lambda m: None)
    rows = [json.loads(l) for l in (tmp_path / "out" / "results.jsonl").read_text().splitlines()]
    by = {r["approach"]: r for r in rows}
    # The shared spec, scenarios and draft are made once; each approach only adds its fixes.
    assert stages.count("spec") == 1 and stages.count("scenarios") == 1 and stages.count("code") == 1
    assert stages.count("repair") == 1 and stages.count("regenerate") == 1
    assert len({r["shared_run"] for r in rows}) == 1
    assert by["one-shot"]["status"] != "verified" and by["one-shot"]["repairs"] == 0
    assert by["one-shot"]["first_visible"] == by["targeted repair"]["first_visible"]  # same starting draft
    assert by["targeted repair"]["status"] == "verified" and by["full regeneration"]["status"] == "verified"
    assert by["one-shot"]["own_cost_usd"] == 0
    assert by["targeted repair"]["total_cost_usd"] > by["one-shot"]["total_cost_usd"]

    text = md.read_text()
    assert "Do not edit by hand" in text and "stand-in" in text
    assert "| one-shot | **0/1** |" in text and "| targeted repair | **1/1** |" in text
    assert "| full regeneration | **1/1** |" in text


def test_failed_shared_stage_and_cost_cap(tmp_path, monkeypatch):
    answers = stand_in_answers(tmp_path)
    answers["spec"] = {"openapi": {"openapi": "3.1.0"}}  # never valid: the shared stage fails
    _patch_model(monkeypatch, answers, [])
    reqs = tmp_path / "broken.md"
    reqs.write_text("Build something.")
    md = bench.run_bench([str(reqs), str(reqs)], out_dir=tmp_path / "out", settings=_settings(tmp_path),
                         sandbox="local", max_cost=0.0015, log=lambda m: None)
    rows = [json.loads(l) for l in (tmp_path / "out" / "results.jsonl").read_text().splitlines()]
    assert len(rows) == 3  # the second API never started: the cap was reached
    assert all(r["status"] == "failing" and r["failed_stage"] == "spec" for r in rows)
    assert "stopped at spec" in md.read_text()


def test_default_set_files_exist():
    for name in bench.DEFAULT_SET:
        assert (bench.REQUIREMENTS / f"{name}.md").exists(), name
