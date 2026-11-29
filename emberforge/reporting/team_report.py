"""`emberforge team`: one static page across every build, for a team lead.

It answers, per project: are the builds verified, how good is the code and the tests, how
much rework did they need, what did they cost, and how clear were the requirements. It also
sets requirements clarity next to outcomes, so the effect of vague requirements is visible.

Everything is read from the run store and each run's files; nothing is scored by a model and
nothing is estimated. Missing measurements show as "-". It is grouped by project on purpose:
it is a tool for finding where requirements or tests need work, not for ranking people.
"""
from __future__ import annotations

import json
import statistics
import time
from dataclasses import dataclass
from html import escape
from pathlib import Path

from ..store import Store
from .html_report import CSS

EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "requirements"


@dataclass
class BuildRow:
    run_id: str
    when: float
    project: str
    author: str
    status: str
    failed_stage: str | None
    first_pass: float | None
    final_pass: float | None
    hidden: str
    repairs: int | None
    rollbacks: int | None
    lint: int | None
    serious_security: int | None
    complexity: int | None
    coverage_gaps: int | None
    mutation: float | None
    guesses: int | None      # assumptions + open questions from SpecForge
    specified: str | None    # requirements checklist: "6/9 (2 partly)"
    criteria: int | None
    cost: float
    seconds: float | None


def _project_from_requirements(run_dir: Path) -> str:
    """Older runs were not tagged: match their requirements to an example, else use the heading."""
    req = run_dir / "requirements.md"
    if not req.exists():
        return "unknown"
    text = req.read_text().strip()
    for example in EXAMPLES.glob("*.md"):
        if example.read_text().strip() == text:
            return example.stem
    first = next((l.lstrip("# ").strip() for l in text.splitlines() if l.strip()), "unknown")
    return first[:40]


def collect(store: Store, *, include_benchmark: bool = False) -> list[BuildRow]:
    rows = []
    for run in store.list_runs():
        kind = run["kind"] or ""
        run_dir = store.runs_dir / run["id"]
        report_file = run_dir / "report.json"
        if kind.startswith("bench") and not include_benchmark:
            continue
        is_build = kind == "build" or (not kind and (run_dir / "requirements.md").exists())
        if not (is_build or (include_benchmark and kind.startswith("bench:") and kind != "bench:shared")):
            continue
        if not report_file.exists():
            continue
        r = json.loads(report_file.read_text())
        q = r.get("quality") or {}
        after, tests, reqs = q.get("code_after") or {}, q.get("tests") or {}, q.get("requirements")
        mutation = run_dir / "mutation.json"
        mscore = json.loads(mutation.read_text()).get("score") if mutation.exists() else None
        criteria = run_dir / "criteria.json"
        first = r["rounds"][0] if r.get("rounds") else None
        rows.append(BuildRow(
            run_id=run["id"], when=run["created_at"],
            project=run["project"] or _project_from_requirements(run_dir),
            author=run["author"] or "unrecorded",
            status=r["status"], failed_stage=r.get("failed_stage"),
            first_pass=(first["passed"] / first["total"]) if first and first["total"] else None,
            final_pass=r["visible"]["pass_rate"] if r["visible"]["total"] else None,
            hidden=f"{r['hidden']['passed']}/{r['hidden']['total']}" if r["hidden"]["total"] else "-",
            repairs=r.get("repair_rounds_used") if r.get("rounds") else None,
            rollbacks=r.get("rollbacks") if r.get("rounds") else None,
            lint=after.get("lint_issues"), serious_security=after.get("serious_security_findings"),
            complexity=after.get("max_complexity"),
            coverage_gaps=len(tests["gaps"]) if tests else None,
            mutation=mscore,
            guesses=(len(reqs["assumptions"]) + len(reqs["gaps"])) if reqs else None,
            specified=_specified(reqs),
            criteria=len(json.loads(criteria.read_text())) if criteria.exists() else None,
            cost=r["cost"]["cost_usd"], seconds=r.get("seconds")))
    return rows


def _specified(reqs: dict | None) -> str | None:
    items = (reqs or {}).get("checklist") or []
    if not items:
        return None
    n = lambda status: sum(i["status"] == status for i in items)  # noqa: E731
    return f"{n('specified')}/{len(items)}" + (f" ({n('partly')} partly)" if n("partly") else "")


def _rank(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    """Rank correlation, -1 to 1; None when it cannot be computed (too few or constant values)."""
    if len(xs) < 5 or len(set(xs)) < 2 or len(set(ys)) < 2:
        return None
    rx, ry = _rank(xs), _rank(ys)
    mx, my = statistics.mean(rx), statistics.mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return round(num / den, 2) if den else None


def _fmt(v, kind: str = "") -> str:
    if v is None:
        return "-"
    if kind == "pct":
        return f"{v:.0%}"
    if kind == "usd":
        return f"${v:.4f}"
    if kind == "num":
        return f"{v:.1f}"
    return str(v)


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return statistics.mean(vals) if vals else None


def render(rows: list[BuildRow], *, title: str = "EmberForge team report") -> str:
    h = escape
    projects: dict[str, list[BuildRow]] = {}
    for r in rows:
        projects.setdefault(r.project, []).append(r)
    verified = [r for r in rows if r.status == "verified"]
    total_cost = sum(r.cost for r in rows)
    period = (f"{time.strftime('%Y-%m-%d', time.localtime(min(r.when for r in rows)))} to "
              f"{time.strftime('%Y-%m-%d', time.localtime(max(r.when for r in rows)))}") if rows else "-"

    parts = [f"<h1>{h(title)}</h1>",
             f'<p class="sub">{len(rows)} builds across {len(projects)} projects · {period} · '
             f"model cost ${total_cost:.4f}</p>",
             '<p class="note">Everything here is measured by the pipeline (tests, Ruff, Bandit, Radon, '
             "mutation testing, SpecForge's requirements review); nothing is scored by a model, and "
             '"-" means not measured. Grouped by project: it shows where requirements or tests need '
             "work, not who to rank.</p>",
             '<div class="tiles">',
             f'<div class="tile"><div class="v">{len(verified)}/{len(rows)}</div><div class="k">builds verified</div></div>',
             f'<div class="tile"><div class="v">{_fmt(_mean([r.first_pass for r in rows]), "pct")}</div>'
             '<div class="k">tests passing on first draft (mean)</div></div>',
             f'<div class="tile"><div class="v">{_fmt(_mean([r.repairs for r in rows]), "num")}</div>'
             '<div class="k">repairs per build (mean)</div></div>',
             f'<div class="tile"><div class="v">{_fmt(_mean([r.mutation for r in rows]), "pct")}</div>'
             '<div class="k">mutation score (mean, where run)</div></div>',
             f'<div class="tile"><div class="v">{_fmt(total_cost / len(verified), "usd") if verified else "-"}</div>'
             '<div class="k">model cost per verified API</div></div>', "</div>"]

    parts += ["<h2>By project</h2>",
              "<table><tr><th>Project</th><th>Builds</th><th>Verified</th><th>Latest</th>"
              "<th>First draft (mean)</th><th>Repairs (mean)</th><th>Rollbacks</th>"
              "<th>Serious security</th><th>Worst complexity</th><th>Coverage gaps</th><th>Mutation score</th>"
              "<th>Areas specified</th><th>Requirement guesses</th><th>Cost</th></tr>"]
    for name, rs in sorted(projects.items()):
        latest = max(rs, key=lambda r: r.when)
        parts.append(
            f"<tr><td>{h(name)}</td><td>{len(rs)}</td><td>{sum(r.status == 'verified' for r in rs)}</td>"
            f"<td>{h(latest.status)}{' (' + h(latest.failed_stage) + ')' if latest.failed_stage else ''}</td>"
            f"<td>{_fmt(_mean([r.first_pass for r in rs]), 'pct')}</td><td>{_fmt(_mean([r.repairs for r in rs]), 'num')}</td>"
            f"<td>{sum(r.rollbacks or 0 for r in rs)}</td><td>{_fmt(latest.serious_security)}</td>"
            f"<td>{_fmt(latest.complexity)}</td><td>{_fmt(latest.coverage_gaps)}</td>"
            f"<td>{_fmt(next((r.mutation for r in sorted(rs, key=lambda r: -r.when) if r.mutation is not None), None), 'pct')}</td>"
            f"<td>{_fmt(latest.specified)}</td><td>{_fmt(latest.guesses)}</td><td>${sum(r.cost for r in rs):.4f}</td></tr>")
    parts.append('</table><p class="note">Latest-build columns describe the most recent build of each project. '
                 "Requirement guesses = assumptions SpecForge had to make + questions the requirements left open.</p>")

    clear = [r for r in rows if r.guesses is not None and r.first_pass is not None]
    parts += ["<h2>Requirements clarity and outcomes</h2>",
              "<p>Each build's requirement guesses next to what followed. Fewer guesses means the "
              "requirements said more; more guesses means Muse Ember had to decide more on its own.</p>",
              "<table><tr><th>Build</th><th>Project</th><th>Criteria</th><th>Areas specified</th><th>Requirement guesses</th>"
              "<th>First draft</th><th>Repairs</th><th>Worst complexity</th><th>Status</th><th>Cost</th></tr>"]
    for r in sorted(clear, key=lambda r: r.guesses):
        parts.append(f"<tr><td><a href=\"runs/{h(r.run_id)}/report.html\"><code>{h(r.run_id)}</code></a></td>"
                     f"<td>{h(r.project)}</td><td>{_fmt(r.criteria)}</td><td>{_fmt(r.specified)}</td><td>{r.guesses}</td>"
                     f"<td>{_fmt(r.first_pass, 'pct')}</td><td>{_fmt(r.repairs)}</td><td>{_fmt(r.complexity)}</td>"
                     f"<td>{h(r.status)}</td><td>${r.cost:.4f}</td></tr>")
    parts.append("</table>")
    findings = []
    for label, values in (("repairs", [r.repairs for r in clear]), ("worst complexity", [r.complexity for r in clear]),
                          ("first-draft pass rate", [r.first_pass for r in clear])):
        pairs = [(r.guesses, v) for r, v in zip(clear, values) if v is not None]
        rho = spearman([p[0] for p in pairs], [p[1] for p in pairs])
        if rho is not None:
            findings.append(f"requirement guesses vs {label}: rank correlation {rho:+.2f} over {len(pairs)} builds")
    parts.append(("<ul>" + "".join(f"<li>{h(f)}</li>" for f in findings) + "</ul>"
                  '<p class="note">Rank correlation from -1 to +1; with this few builds it is a hint, not proof.</p>')
                 if findings else '<p class="note">Too few builds with both measures to compute a correlation (5 needed).</p>')

    authors: dict[str, list[BuildRow]] = {}
    for r in rows:
        authors.setdefault(r.author, []).append(r)
    parts += ["<h2>Builds by person</h2>",
              '<p class="note">Counts only, to see where support or clearer requirements would help.</p>',
              "<table><tr><th>Person</th><th>Builds</th><th>Verified</th><th>Projects</th><th>Cost</th></tr>",
              *[f"<tr><td>{h(a)}</td><td>{len(rs)}</td><td>{sum(r.status == 'verified' for r in rs)}</td>"
                f"<td>{h(', '.join(sorted({r.project for r in rs})))}</td><td>${sum(r.cost for r in rs):.4f}</td></tr>"
                for a, rs in sorted(authors.items())], "</table>"]

    parts += ["<h2>All builds</h2><table><tr><th>When</th><th>Build</th><th>Project</th><th>Person</th>"
              "<th>Status</th><th>First draft</th><th>Final</th><th>Hidden</th><th>Repairs</th><th>Cost</th></tr>",
              *[f"<tr><td>{time.strftime('%m-%d %H:%M', time.localtime(r.when))}</td>"
                f"<td><a href=\"runs/{h(r.run_id)}/report.html\"><code>{h(r.run_id)}</code></a></td>"
                f"<td>{h(r.project)}</td><td>{h(r.author)}</td><td>{h(r.status)}</td><td>{_fmt(r.first_pass, 'pct')}</td>"
                f"<td>{_fmt(r.final_pass, 'pct')}</td><td>{h(r.hidden)}</td><td>{_fmt(r.repairs)}</td><td>${r.cost:.4f}</td></tr>"
                for r in sorted(rows, key=lambda r: -r.when)], "</table>"]
    return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{h(title)}</title><style>{CSS}</style></head><body><main>{''.join(parts)}</main></body></html>\n")


def write(store: Store, out: Path | None = None, *, include_benchmark: bool = False) -> Path:
    out = Path(out) if out else store.home / "team-report.html"
    out.write_text(render(collect(store, include_benchmark=include_benchmark)))
    return out
