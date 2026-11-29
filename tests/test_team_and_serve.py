import json
from pathlib import Path

import httpx
import pytest

from emberforge.reporting import team_report as tr
from emberforge.serve import serve
from emberforge.store import Store

ROOT = Path(__file__).resolve().parents[1]


def fake_build(store: Store, *, project, author, status="verified", first=(5, 10), repairs=1, guesses=3,
               complexity=4, cost=0.01, kind="build", mutation=None):
    run_id, run_dir = store.new_run()
    store.tag_run(run_id, author=author, project=project, kind=kind)
    (run_dir / "requirements.md").write_text("# Something\n")
    report = {"status": status, "rounds": [{"round": 0, "passed": first[0], "total": first[1]}],
              "visible": {"total": 10, "passed": 10, "failed": 0, "pass_rate": 1.0},
              "hidden": {"total": 3, "passed": 3, "failed": 0, "pass_rate": 1.0},
              "repair_rounds_used": repairs, "rollbacks": 0, "cost": {"cost_usd": cost}, "seconds": 60,
              "quality": {"code_after": {"lint_issues": 1, "serious_security_findings": 0, "max_complexity": complexity},
                          "tests": {"gaps": ["x"]}, "requirements": {"assumptions": ["a"] * guesses, "gaps": []}}}
    (run_dir / "report.json").write_text(json.dumps(report))
    (run_dir / "criteria.json").write_text(json.dumps([{"id": "AC-1"}] * 4))
    if mutation is not None:
        (run_dir / "mutation.json").write_text(json.dumps({"score": mutation}))
    return run_id


def test_team_report_groups_by_project_and_relates_clarity_to_outcomes(tmp_path):
    store = Store(tmp_path)
    for i, (g, rep, cx) in enumerate([(1, 0, 3), (3, 1, 5), (6, 1, 9), (9, 2, 14), (14, 3, 30)]):
        fake_build(store, project="inventory" if i % 2 else "todo", author="ana" if i < 3 else "ben",
                   guesses=g, repairs=rep, complexity=cx, mutation=0.8 if i == 4 else None)
    fake_build(store, project="todo", author="bench", kind="bench:targeted repair")
    rows = tr.collect(store)
    assert len(rows) == 5  # the benchmark run is left out by default
    assert len(tr.collect(store, include_benchmark=True)) == 6
    html = tr.render(rows)
    for needle in ("By project", "Requirements clarity and outcomes", "Builds by person", "inventory", "todo",
                   "requirement guesses vs repairs: rank correlation +0.97 over 5 builds",
                   "requirement guesses vs worst complexity: rank correlation +1.00", "80%"):
        assert needle in html, needle
    out = tr.write(store)
    assert out == tmp_path / "team-report.html" and out.read_text() == tr.render(tr.collect(store))


def test_too_few_builds_for_a_correlation(tmp_path):
    store = Store(tmp_path)
    fake_build(store, project="p", author="a")
    assert "Too few builds" in tr.render(tr.collect(store))


def test_spearman():
    assert tr.spearman([1, 2, 3, 4, 5], [2, 4, 6, 8, 10]) == 1.0
    assert tr.spearman([1, 2, 3, 4, 5], [5, 4, 3, 2, 1]) == -1.0
    assert tr.spearman([1, 2, 3], [1, 2, 3]) is None           # too few
    assert tr.spearman([1, 1, 1, 1, 1], [1, 2, 3, 4, 5]) is None  # no variation


def test_untagged_runs_get_their_project_from_the_requirements(tmp_path):
    store = Store(tmp_path)
    run_id, run_dir = store.new_run()
    (run_dir / "requirements.md").write_text((ROOT / "examples/requirements/todo.md").read_text())
    assert tr._project_from_requirements(run_dir) == "todo"
    (run_dir / "requirements.md").write_text("# Pet Shop\n\nStuff")
    assert tr._project_from_requirements(run_dir) == "Pet Shop"


def test_model_text_in_the_team_report_is_escaped(tmp_path):
    store = Store(tmp_path)
    fake_build(store, project="<script>x</script>", author="<b>me</b>")
    html = tr.render(tr.collect(store))
    assert "<script>x" not in html and "&lt;script&gt;" in html


def test_serve_runs_the_app_and_cleans_up(tmp_path):
    run_dir = tmp_path / "run"
    (run_dir / "final").mkdir(parents=True)
    (run_dir / "final" / "main.py").write_text((ROOT / "examples/todo_api/app/main.py").read_text())
    seen = {}

    def check_while_serving(seconds):
        base = seen["base"]
        seen["docs"] = httpx.get(base + "/docs", timeout=5).status_code
        seen["minutes"] = seconds / 60
    lines = []

    def log(m):
        lines.append(m)
        if m.startswith("Serving"):
            seen["base"] = m.rsplit(" at ", 1)[1]
    base = serve(run_dir, sandbox="local", minutes=0.5, log=log, wait=check_while_serving)
    assert seen["docs"] == 200 and seen["minutes"] == 0.5
    assert any("/docs" in l for l in lines) and lines[-1].startswith("Stopped")
    with pytest.raises(httpx.HTTPError):
        httpx.get(base + "/docs", timeout=2)  # stopped afterwards


def test_serve_needs_an_app(tmp_path):
    with pytest.raises(FileNotFoundError):
        serve(tmp_path, sandbox="local", log=lambda m: None, wait=lambda s: None)
