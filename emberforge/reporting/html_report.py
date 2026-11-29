"""A self-contained report.html for one run: no scripts, no external files, no server.

It shows only what the run measured. Anything not measured says so; nothing is scored.
"""
from __future__ import annotations

from html import escape

from ..schemas import CodeQuality, Report

CSS = """
:root { --bg:#fff; --fg:#1d1d1f; --muted:#6e6e73; --line:#e5e5ea; --card:#f7f7f9;
        --ok:#1f7a4d; --okbg:#e6f4ec; --warn:#8a5a00; --warnbg:#fdf1dc; --bad:#a31d1d; --badbg:#fbe9e9; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#161618; --fg:#f2f2f4; --muted:#a1a1a6; --line:#2c2c30; --card:#1f1f22;
          --ok:#5fd39a; --okbg:#173326; --warn:#f3c26b; --warnbg:#3a2c12; --bad:#ff8a8a; --badbg:#3d1a1a; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.55 -apple-system, "Segoe UI", sans-serif; }
main { max-width: 980px; margin: 0 auto; padding: 32px 24px 64px; }
h1 { font-size: 22px; font-weight: 600; margin: 0 0 4px; }
h2 { font-size: 17px; font-weight: 600; margin: 32px 0 10px; }
.sub { color: var(--muted); margin: 0 0 20px; }
.status { border-radius: 12px; padding: 16px 20px; margin-bottom: 20px; }
.status b { font-size: 18px; text-transform: uppercase; letter-spacing: .02em; }
.status ul { margin: 8px 0 0; padding-left: 20px; }
.verified { background: var(--okbg); color: var(--ok); }
.visible-only { background: var(--warnbg); color: var(--warn); }
.failing { background: var(--badbg); color: var(--bad); }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
.tile { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; }
.tile .v { font-size: 22px; font-weight: 600; }
.tile .k { color: var(--muted); font-size: 13px; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: left; padding: 7px 10px; border-bottom: 1px solid var(--line); vertical-align: top; }
th { color: var(--muted); font-weight: 500; }
td.c { text-align: center; }
.yes { color: var(--ok); } .no { color: var(--bad); font-weight: 600; } .na { color: var(--muted); }
.better { color: var(--ok); } .worse { color: var(--bad); }
code { font: 13px ui-monospace, Menlo, monospace; }
.note { color: var(--muted); font-size: 13px; }
"""


def _h(x) -> str:
    return escape(str(x))


def _tile(value, label) -> str:
    return f'<div class="tile"><div class="v">{_h(value)}</div><div class="k">{_h(label)}</div></div>'


def _delta(before: CodeQuality | None, after: CodeQuality | None, attr: str, higher_is_better: bool) -> str:
    if after is None:
        return '<td class="na">not measured</td>' * 2
    a = getattr(after, attr)
    if before is None:
        return f'<td class="na">not measured</td><td>{_h(a)}</td>'
    b = getattr(before, attr)
    cls = "" if a == b else ("better" if (a > b) == higher_is_better else "worse")
    return f"<td>{_h(b)}</td><td class=\"{cls}\">{_h(a)}</td>"


def _mark(value) -> str:
    if value is None:
        return '<td class="c na">n/a</td>'
    return '<td class="c yes">✓</td>' if value else '<td class="c no">✗</td>'


def render_html(r: Report) -> str:
    parts = [f"<h1>EmberForge run {_h(r.run_id)}</h1>",
             f'<p class="sub">Sandbox: {_h(r.sandbox)} · {_h(r.seconds)} s · '
             f'{_h(r.cost.calls)} model call(s) · ${r.cost.cost_usd:.4f}</p>',
             f'<div class="status {_h(r.status)}"><b>{_h(r.status)}</b><ul>'
             + "".join(f"<li>{_h(x)}</li>" for x in r.reasons) + "</ul></div>",
             '<div class="tiles">',
             _tile(f"{r.initial_visible_pass_rate:.0%}", "visible tests passing, first draft"),
             _tile(f"{r.visible.pass_rate:.0%}", f"visible tests passing, reported ({r.visible.passed}/{r.visible.total})"),
             _tile(f"{r.hidden.passed}/{r.hidden.total}", "hidden tests passing"),
             _tile(f"{r.repair_rounds_used} ({r.rollbacks} rolled back)", "repairs"),
             _tile(f"${r.cost.cost_usd:.4f}", "model cost"),
             "</div>"]

    if r.rounds:
        parts += ["<h2>Rounds</h2><table><tr><th>Round</th><th>Visible passing</th><th>Fixed</th>"
                  "<th>Broke</th><th>Outcome</th><th>Repair made after this round</th></tr>"]
        for rd in r.rounds:
            outcome = "rolled back" if rd.rolled_back else ("reported" if rd.round == r.best_round else "kept")
            parts.append(f"<tr><td>{rd.round}</td><td>{rd.passed}/{rd.total}</td><td>{len(rd.fixed)}</td>"
                         f"<td>{len(rd.regressed)}</td><td>{outcome}</td><td>{_h(rd.repair or '')}</td></tr>")
        parts.append("</table>")

    q = r.quality
    if q and q.code_after:
        b, a = q.code_before, q.code_after
        parts += ["<h2>Code quality</h2>",
                  '<p class="note">Measured on the files; the code is never run for this. '
                  "Ruff rules E501 and B008 are off (line length; FastAPI's Depends pattern).</p>",
                  "<table><tr><th>Measure</th><th>First draft</th><th>Reported code</th></tr>"]
        for label, attr, hib in (("Lint issues (Ruff)", "lint_issues", False),
                                 ("Security findings (Bandit)", "security_findings", False),
                                 ("Serious security findings", "serious_security_findings", False),
                                 ("Worst function complexity (Radon)", "max_complexity", False),
                                 ("Maintainability index (Radon, 0–100)", "maintainability", True),
                                 ("Lines of code", "lines", False)):
            parts.append(f"<tr><td>{_h(label)}</td>{_delta(b, a, attr, hib)}</tr>")
        parts.append("</table>")
        if a.findings:
            parts += ["<table><tr><th>Tool</th><th>Rule</th><th>Severity</th><th>Where</th><th>Finding</th></tr>",
                      *[f"<tr><td>{_h(f.tool)}</td><td><code>{_h(f.code)}</code></td><td>{_h(f.severity)}</td>"
                        f"<td><code>{_h(f.file)}:{f.line}</code></td><td>{_h(f.message)}</td></tr>" for f in a.findings],
                      "</table>"]
        if a.errors:
            parts.append(f'<p class="note">Not measured: {_h("; ".join(a.errors))}</p>')

    if q and q.tests:
        t = q.tests
        parts += ["<h2>Test coverage</h2>",
                  f"<p>{t.scenarios} scenarios ({t.hidden_scenarios} hidden) cover {t.endpoints_covered} of "
                  f"{t.endpoints} endpoints and {t.criteria_covered} of {t.criteria} acceptance criteria. "
                  "Schemathesis spec tests run on every endpoint as well.</p>",
                  "<table><tr><th>Endpoint</th><th>Scenarios</th><th>Success</th><th>No login (401)</th>"
                  "<th>Other user (403)</th><th>Unknown id (404)</th><th>Invalid input (422)</th><th>Boundary</th></tr>"]
        for e in t.per_endpoint:
            parts.append(f"<tr><td><code>{_h(e.endpoint)}</code></td><td class=\"c\">{e.scenarios}</td>"
                         + "".join(_mark(getattr(e, k)) for k in
                                   ("success", "missing_auth", "other_user", "not_found", "invalid_input", "boundary"))
                         + "</tr>")
        parts.append('</table><p class="note">n/a: the spec makes that kind of test inapplicable to the endpoint.</p>')
        if t.gaps:
            parts += ["<ul>", *[f"<li>{_h(g)}</li>" for g in t.gaps], "</ul>"]

    if q and q.requirements and (q.requirements.assumptions or q.requirements.gaps or q.requirements.checklist):
        parts.append("<h2>Requirements review</h2>")
        if q.requirements.checklist:
            c = q.requirements.counts()
            marks = {"specified": '<span class="yes">specified</span>', "partly": "partly",
                     "missing": '<span class="no">missing</span>'}
            parts += [f"<p>{c.get('specified', 0)} of {len(q.requirements.checklist)} areas specified, "
                      f"{c.get('partly', 0)} partly, {c.get('missing', 0)} missing. Judged by SpecForge against "
                      "the requirements as written, with evidence.</p>",
                      "<table><tr><th>Area</th><th>Status</th><th>Evidence</th></tr>",
                      *[f"<tr><td>{_h(i.area)}</td><td>{marks.get(i.status, _h(i.status))}</td>"
                        f"<td>{_h(i.evidence)}</td></tr>" for i in q.requirements.checklist], "</table>"]
        if q.requirements.assumptions:
            parts += ["<p><b>Assumptions SpecForge made</b></p><ul>",
                      *[f"<li>{_h(x)}</li>" for x in q.requirements.assumptions], "</ul>"]
        if q.requirements.gaps:
            parts += ["<p><b>Left open by the requirements</b></p><ul>",
                      *[f"<li>{_h(x)}</li>" for x in q.requirements.gaps], "</ul>"]

    if r.cost_by_stage:
        parts += ["<h2>Model cost by stage</h2><table><tr><th>Stage</th><th>Cost (USD)</th></tr>",
                  *[f"<tr><td>{_h(k)}</td><td>${v:.4f}</td></tr>" for k, v in r.cost_by_stage.items()],
                  f"<tr><th>Total</th><th>${r.cost.cost_usd:.4f}</th></tr></table>"]

    if r.failing_tests:
        parts += ["<h2>Failing tests</h2><table><tr><th>Kind</th><th>Test</th><th>First line</th></tr>",
                  *[f"<tr><td>{_h(t.kind)}</td><td>{_h(t.id)}</td><td>"
                    f"{_h((t.message.strip().splitlines() or [''])[0][:240])}</td></tr>" for t in r.failing_tests],
                  "</table>"]
    if r.notes:
        parts += ["<h2>Notes</h2><ul>", *[f"<li>{_h(n)}</li>" for n in r.notes], "</ul>"]
    if r.final_app:
        parts.append(f'<p class="note">Final code: <code>{_h(r.final_app)}</code></p>')

    return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>EmberForge {_h(r.run_id)} · {_h(r.status)}</title><style>{CSS}</style></head>"
            f"<body><main>{''.join(parts)}</main></body></html>\n")
