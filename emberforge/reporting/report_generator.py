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
    if r.notes:
        lines += ["## Notes", *[f"- {n}" for n in r.notes], ""]
    if r.failing_tests:
        lines += ["## Failing tests", ""]
        for t in r.failing_tests:
            first = t.message.strip().splitlines()[0] if t.message.strip() else ""
            lines.append(f"- `{t.kind}` {t.id}: {first[:200]}")
    return "\n".join(lines) + "\n"


def write_report(report: Report, run_dir: Path) -> Path:
    """Write report.json and report.md into run_dir; return the Markdown path."""
    (run_dir / "report.json").write_text(report.model_dump_json(indent=2))
    md = run_dir / "report.md"
    md.write_text(render_markdown(report))
    return md
