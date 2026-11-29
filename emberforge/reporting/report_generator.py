"""Turns a run's Report into report.json and report.md."""
from __future__ import annotations

from pathlib import Path

from ..schemas import Report


def render_markdown(r: Report) -> str:
    lines = [
        f"# EmberForge run {r.run_id}", "",
        f"**Status:** {r.status}  ",
        f"**Sandbox:** {r.sandbox}  ",
        f"**Time:** {r.seconds} s", "",
        "| Metric | Value |", "|---|---|",
        f"| Visible pass rate before repair | {r.initial_visible_pass_rate:.0%} |",
        f"| Visible pass rate after repair | {r.visible.pass_rate:.0%} ({r.visible.passed}/{r.visible.total}) |",
        f"| Hidden pass rate | {r.hidden.pass_rate:.0%} ({r.hidden.passed}/{r.hidden.total}) |",
        f"| Repair rounds | {r.repair_rounds_used} ({r.rollbacks} rolled back) |",
        f"| Checked against locked spec | {'yes' if r.contract_checked else 'no'} |",
        f"| Model calls | {r.cost.calls} |",
        f"| Cost | ${r.cost.cost_usd:.4f} |",
        f"| Budget left | ${r.budget_remaining_usd:.2f} |", "",
    ]
    if r.reasons:
        lines += ["## Why this status", *[f"- {x}" for x in r.reasons], ""]
    if r.cost_by_stage:
        lines += ["## Model cost by stage", "", "| Stage | Cost |", "|---|---|",
                  *[f"| {k} | ${v:.4f} |" for k, v in r.cost_by_stage.items()], ""]
    if r.final_app:
        lines += [f"Final code: `{r.final_app}`", ""]
    if len(r.rounds) > 1:
        lines += ["## Rounds", "", "| Round | Visible passed | Fixed | Broke | Kept |", "|---|---|---|---|---|"]
        for rd in r.rounds:
            kept = "rolled back" if rd.rolled_back else ("best" if rd.round == r.best_round else "yes")
            lines.append(f"| {rd.round} | {rd.passed}/{rd.total} | {len(rd.fixed)} | {len(rd.regressed)} | {kept} |")
        lines.append("")
    lines += _quality_markdown(r)
    if r.notes:
        lines += ["## Notes", *[f"- {n}" for n in r.notes], ""]
    if r.failing_tests:
        lines += ["## Failing tests", ""]
        for t in r.failing_tests:
            first = t.message.strip().splitlines()[0] if t.message.strip() else ""
            lines.append(f"- `{t.kind}` {t.id}: {first[:200]}")
    return "\n".join(lines) + "\n"


def _quality_markdown(r: Report) -> list[str]:
    q = r.quality
    if q is None:
        return []
    out = ["## Quality evidence", ""]
    before, after = q.code_before, q.code_after
    if after:
        def col(x, attr):
            return "not measured" if x is None else str(getattr(x, attr))
        out += ["| Code | First draft | Reported code |", "|---|---|---|",
                *[f"| {label} | {col(before, a)} | {col(after, a)} |" for label, a in (
                    ("Lint issues (Ruff)", "lint_issues"), ("Security findings (Bandit)", "security_findings"),
                    ("Serious security findings", "serious_security_findings"),
                    ("Worst function complexity (Radon)", "max_complexity"),
                    ("Maintainability index (Radon, 0-100)", "maintainability"), ("Lines", "lines"))], ""]
        serious = [f for f in after.findings if f.tool == "bandit" and f.severity in ("MEDIUM", "HIGH")]
        if serious:
            out += ["**Serious security findings in the reported code:**", *[
                f"- {f.code} ({f.severity}) {f.file}:{f.line}: {f.message}" for f in serious], ""]
        if after.errors:
            out += [f"Not measured: {'; '.join(after.errors)}", ""]
    if q.tests:
        t = q.tests
        out += [f"Tests: {t.scenarios} scenarios ({t.hidden_scenarios} hidden) cover {t.endpoints_covered} of "
                f"{t.endpoints} endpoints and {t.criteria_covered} of {t.criteria} acceptance criteria.", ""]
        out += ["Coverage gaps:", *[f"- {g}" for g in t.gaps], ""] if t.gaps else ["No coverage gaps.", ""]
    if q.requirements and q.requirements.checklist:
        c = q.requirements.counts()
        out += [f"Requirements coverage: {c.get('specified', 0)} specified, {c.get('partly', 0)} partly, "
                f"{c.get('missing', 0)} missing (of {len(q.requirements.checklist)} areas)", "",
                "| Area | Status | Evidence |", "|---|---|---|",
                *[f"| {i.area} | {i.status} | {i.evidence.replace('|', '/')[:160]} |" for i in q.requirements.checklist], ""]
    if q.requirements and (q.requirements.assumptions or q.requirements.gaps):
        if q.requirements.assumptions:
            out += ["Assumptions SpecForge made:", *[f"- {a}" for a in q.requirements.assumptions], ""]
        if q.requirements.gaps:
            out += ["Left open by the requirements:", *[f"- {g}" for g in q.requirements.gaps], ""]
    return out


def write_report(report: Report, run_dir: Path) -> Path:
    """Write report.json, report.md and report.html into run_dir; return the Markdown path."""
    from .html_report import render_html

    (run_dir / "report.json").write_text(report.model_dump_json(indent=2))
    md = run_dir / "report.md"
    md.write_text(render_markdown(report))
    (run_dir / "report.html").write_text(render_html(report))
    return md
