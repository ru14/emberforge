import importlib.util
import json
from pathlib import Path

from emberforge.quality import code_quality, test_quality
from emberforge.reporting.html_report import render_html
from emberforge.schemas import (CallCost, QualityEvidence, Report, RequirementsReview, RoundRecord,
                                Scenario, Tally, TestResult)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "todo_api"


# code quality --------------------------------------------------------------------------
def test_clean_code_measures_clean():
    q = code_quality.analyze(SAMPLE / "app")
    assert q.files == 1 and q.lines > 50 and q.errors == []
    assert q.lint_issues == 0 and q.security_findings == 0
    assert 1 <= q.max_complexity <= 10 and 0 < q.maintainability <= 100


def test_findings_are_measured_without_running_the_code(tmp_path):
    marker = tmp_path / "ran.txt"
    (tmp_path / "main.py").write_text(
        "import os, json\n"                              # F401: json unused
        "from fastapi import FastAPI\n"
        f"open({str(marker)!r}, 'w').write('x')\n"       # would create the file if executed
        "app = FastAPI()\n"
        "def f(x):\n    return eval(x)\n")              # bandit B307 (MEDIUM)
    q = code_quality.analyze(tmp_path)
    assert not marker.exists()  # analysis never executes the code
    assert any(f.code == "F401" for f in q.findings)
    assert q.serious_security_findings >= 1
    assert any(f.tool == "bandit" and f.code == "B307" for f in q.findings)


def test_serious_findings_are_always_listed(tmp_path):
    lines = ["import os", "def f(x):", "    return eval(x)"] + [f"import m{i}" for i in range(60)]
    (tmp_path / "main.py").write_text("\n".join(lines) + "\n")
    q = code_quality.analyze(tmp_path)
    assert len(q.findings) <= code_quality.MAX_LISTED and q.lint_issues > code_quality.MAX_LISTED
    assert q.findings[0].tool == "bandit"  # never pushed out by lint noise


def test_fastapi_patterns_are_not_flagged(tmp_path):
    (tmp_path / "main.py").write_text(
        "from fastapi import Depends, FastAPI\n\napp = FastAPI()\n\n\ndef user():\n    return 'u'\n\n\n"
        "@app.get('/x', responses={401: {'description': 'a very long description that goes past the "
        "eighty-eight character limit easily'}})\ndef x(u: str = Depends(user)):\n    return {'u': u}\n")
    assert code_quality.analyze(tmp_path).lint_issues == 0  # B008 and E501 are off


def test_no_files_is_reported_not_guessed(tmp_path):
    assert code_quality.analyze(tmp_path).errors == ["no Python files found"]


# test quality --------------------------------------------------------------------------
def sample_spec() -> dict:
    s = importlib.util.spec_from_file_location("sample_q", SAMPLE / "app" / "main.py")
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m.app.openapi()


def sample_scenarios() -> list[Scenario]:
    return [Scenario.model_validate({**s, "criteria": ["AC-1"]})
            for s in json.loads((SAMPLE / "scenarios.json").read_text())["scenarios"]]


def test_coverage_matrix_of_the_sample():
    q = test_quality.measure(sample_spec(), ["AC-1", "AC-2"], sample_scenarios(), [])
    cov = {e.endpoint: e for e in q.per_endpoint}
    assert q.endpoints == 6 and q.criteria_covered == 1
    assert cov["GET /health"].scenarios == 0 and cov["GET /health"].missing_auth is None
    post = cov["POST /todos"]
    assert post.success and post.missing_auth and post.invalid_input and post.boundary
    assert post.not_found is None  # no path parameter, so a 404 test does not apply
    assert post.other_user is False  # the sample declares 403 on every route, so it applies, untested
    patch = cov["PATCH /todos/{todo_id}"]
    assert patch.success and patch.other_user and patch.missing_auth is False  # sample has no 401 test on PATCH
    assert any(g.startswith("PATCH /todos/{todo_id}: no scenario tests a missing or invalid login") for g in q.gaps)
    assert "GET /health: no scenario exercises it (only the spec tests do)" in q.gaps


def test_hidden_scenarios_count_towards_coverage():
    scs = sample_scenarios()
    deleting = [s for s in scs if "delete" in s.name]
    others = [s for s in scs if s not in deleting]
    q = test_quality.measure(sample_spec(), ["AC-1"], others, deleting)
    assert q.hidden_scenarios == len(deleting)
    assert {e.endpoint: e for e in q.per_endpoint}["DELETE /todos/{todo_id}"].success


# HTML report ---------------------------------------------------------------------------
def report(**kw) -> Report:
    base = dict(run_id="r1", status="verified", sandbox="docker", seconds=12.5,
                rounds=[RoundRecord(round=0, passed=5, total=10, repair="fixed <b>bold</b>"),
                        RoundRecord(round=1, passed=10, total=10)],
                visible=Tally(total=10, passed=10, pass_rate=1.0), hidden=Tally(total=3, passed=3, pass_rate=1.0),
                cost=CallCost(calls=4, cost_usd=0.0115), budget_remaining_usd=7.9, best_round=1,
                reasons=["All 10 visible tests passed."], cost_by_stage={"spec": 0.002, "repair": 0.0095})
    return Report(**{**base, **kw})


def test_html_report_shows_the_evidence():
    q = QualityEvidence(code_before=code_quality.analyze(SAMPLE / "app"), code_after=code_quality.analyze(SAMPLE / "app"),
                        tests=test_quality.measure(sample_spec(), ["AC-1"], sample_scenarios(), []),
                        requirements=RequirementsReview(assumptions=["Titles are trimmed."], gaps=["Restore after delete?"]))
    html = render_html(report(quality=q))
    for needle in ("<b>verified</b>", "Code quality", "Test coverage", "Requirements review", "Titles are trimmed.",
                   "PATCH /todos/{todo_id}", "Model cost by stage", "$0.0115", "50%", "3/3"):
        assert needle in html, needle
    assert "<script" not in html


def test_model_text_is_escaped():
    evil = '<script>alert(1)</script>'
    html = render_html(report(
        reasons=[evil], notes=[evil],
        rounds=[RoundRecord(round=0, passed=1, total=2, repair=evil)],
        failing_tests=[TestResult(id=evil, kind="scenario", outcome="failed", message=evil)],
        quality=QualityEvidence(requirements=RequirementsReview(assumptions=[evil], gaps=[evil]))))
    assert "<script>" not in html and html.count("&lt;script&gt;") >= 6


def test_missing_measurements_say_so():
    html = render_html(report(quality=QualityEvidence(code_after=code_quality.analyze(SAMPLE / "app"))))
    assert "not measured" in html  # no first-draft analysis


def test_reports_show_the_requirements_checklist():
    from emberforge.reporting.report_generator import render_markdown
    from emberforge.schemas import RequirementCheck
    checklist = [RequirementCheck(area="data", status="specified", evidence="title 1 to 100"),
                 RequirementCheck(area="limits", status="missing", evidence="no <script> limit")]
    r = report(quality=QualityEvidence(requirements=RequirementsReview(checklist=checklist)))
    html = render_html(r)
    assert "1 of 2 areas specified, 0 partly, 1 missing" in html and "&lt;script&gt;" in html
    assert "Requirements coverage: 1 specified, 0 partly, 1 missing (of 2 areas)" in render_markdown(r)
