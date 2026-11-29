import json

from emberforge import coach
from test_specforge import scripted_gateway

ANSWER = {
    "checklist": [{"area": "data", "status": "missing", "evidence": "no fields"},
                  {"area": "limits", "status": "weird"}],          # malformed: dropped, not fatal
    "questions": [f"Question {i}?" for i in range(12)],
    "suggestions": [{"area": "data", "add": "A product name is 3 to 100 characters. (suggested)"}],
    "improved": "# Inventory\n\nBuild an inventory API.\n\n## Data (suggested)\nA product name is 3 to 100 characters. (suggested)\n",
}


def test_coach_reports_and_never_overwrites(tmp_path, make_settings):
    reqs = tmp_path / "vague.md"
    reqs.write_text("Build an inventory API.")
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [json.dumps(ANSWER)])
    result = coach.coach(gw, reqs)
    assert len(result.checklist) == 9 and result.checklist[0].status == "missing"
    assert {c.area: c.status for c in result.checklist}["limits"] == "not assessed"
    assert len(result.questions) == 8
    report, improved = coach.write(result, reqs)
    assert reqs.read_text() == "Build an inventory API."  # the original is never changed
    assert improved.name == "vague.improved.md" and "(suggested)" in improved.read_text()
    text = report.read_text()
    assert "0 of 9 areas specified" in text and "Decisions for the team" in text and "Suggested additions" in text


def test_a_draft_that_drops_the_original_is_retried(tmp_path, make_settings):
    reqs = tmp_path / "long.md"
    reqs.write_text("Build an inventory API. " * 40)
    short = {**ANSWER, "improved": "too short"}
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [json.dumps(short), json.dumps({**ANSWER, "improved": "x" * 2000})])
    coach.coach(gw, reqs)
    assert len(sent) == 2 and "keeping everything the team wrote" in sent[1]
