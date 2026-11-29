import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import httpx

from emberforge import scale
from emberforge.config import Settings
from emberforge.gateway import Gateway
from emberforge.store import Store


def settings(tmp_path):
    return Settings(api_base="x", api_key="x", model="stand-in", price_in_per_mtok=1, price_out_per_mtok=1,
                    budget_usd=10, home=tmp_path / "home")


def fake_report(run_id, status, cost):
    tally = SimpleNamespace(passed=9 if status == "verified" else 5, total=10)
    return SimpleNamespace(run_id=run_id, status=status, failed_stage=None, quality=None,
                           rounds=[SimpleNamespace(passed=5, total=10)], visible=tally,
                           hidden=SimpleNamespace(passed=3, total=3), repair_rounds_used=1, rollbacks=0,
                           cost=SimpleNamespace(cost_usd=cost, calls=4), seconds=60.0)


def test_requirements_are_written_once_and_marked(tmp_path, make_settings):
    sent = []

    def handler(request):
        sent.append(request)
        body = "# Gym API\n\nMembers book classes.\n\n## Endpoints\n- POST /classes ...\n" + "x" * 200
        return httpx.Response(200, json={"choices": [{"message": {"content": body}}], "usage": {}})
    gw = Gateway(make_settings(), Store(tmp_path), client=httpx.Client(transport=httpx.MockTransport(handler)))
    paths = scale.write_requirements(gw, ["gym class bookings", "food bank"], tmp_path / "reqs", log=lambda m: None)
    assert [p.name for p in paths] == ["gym-class-bookings.md", "food-bank.md"]
    assert paths[0].read_text().startswith(scale.PROVENANCE)  # clearly marked as model-written
    again = scale.write_requirements(gw, ["gym class bookings"], tmp_path / "reqs", log=lambda m: None)
    assert again == paths[:1] and len(sent) == 2  # reused, no second call


def test_short_answers_are_skipped(tmp_path, make_settings):
    gw = Gateway(make_settings(), Store(tmp_path), client=httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "no"}}], "usage": {}}))))
    assert scale.write_requirements(gw, ["anything"], tmp_path / "reqs", log=lambda m: None) == []


def test_builds_run_in_parallel_and_survive_failures(tmp_path):
    reqs = []
    for i in range(6):
        p = tmp_path / f"api-{i}.md"
        p.write_text("# x")
        reqs.append(p)
    live, peak, lock = [0], [0], threading.Lock()

    def fake_build(path, **kw):
        assert kw["author"] == "scale-run" and kw["project"] == path.stem
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.05)
        with lock:
            live[0] -= 1
        if path.stem == "api-3":
            raise RuntimeError("sandbox exploded")
        return fake_report(f"run-{path.stem}", "verified" if path.stem != "api-1" else "failing", 0.01)

    md = scale.run_scale(reqs, out_dir=tmp_path / "out", settings=settings(tmp_path), workers=3,
                         log=lambda m: None, build_fn=fake_build)
    rows = [json.loads(l) for l in (tmp_path / "out" / "results.jsonl").read_text().splitlines()]
    assert len(rows) == 6 and peak[0] == 3
    assert {r["api"]: r["status"] for r in rows}["api-3"] == "failing"
    text = md.read_text()
    assert "| **Verified** | **4 of 6** |" in text and "Do not edit by hand" in text
    assert "Cost per verified API | $0.0125" in text  # 0.05 over 4 verified


def test_spending_cap_stops_new_builds(tmp_path):
    reqs = []
    for i in range(5):
        p = tmp_path / f"api-{i}.md"
        p.write_text("# x")
        reqs.append(p)
    store = Store(tmp_path / "home")

    def costly_build(path, **kw):
        store.record_call(None, "spec-1", 1, 1, 0.6)  # each build spends $0.60
        return fake_report(f"run-{path.stem}", "verified", 0.6)

    scale.run_scale(reqs, out_dir=tmp_path / "out", settings=settings(tmp_path), workers=1, max_cost=1.0,
                    log=lambda m: None, build_fn=costly_build)
    rows = (tmp_path / "out" / "results.jsonl").read_text().splitlines()
    meta = json.loads((tmp_path / "out" / "meta.json").read_text())
    assert len(rows) == 2 and meta["not_started"] == 3


def test_forty_distinct_domains():
    assert len(scale.DOMAINS) == 40 and len({scale.slug(d) for d in scale.DOMAINS}) == 40
