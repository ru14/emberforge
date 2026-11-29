"""Prompt and token trace: every billed model call, with its full prompt and response.

The hackathon requires a prompt/token trace with each submission. The gateway appends one
JSON line per successful call to `<run folder>/trace.jsonl` (calls outside a run go to
`<home>/trace-unassigned.jsonl`). `emberforge trace` exports everything as one file plus a
Markdown summary whose totals come from the run store's ledger, the same numbers the budget
guard uses.

Traces hold the requirements and prompts in full and live under .emberforge/, which git
ignores. Export with --no-content to share token counts and costs without the text.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict
from pathlib import Path

from .store import Store

UNASSIGNED = "trace-unassigned.jsonl"


def trace_path(store: Store, run_id: str | None) -> Path:
    if run_id and (store.runs_dir / run_id).is_dir():
        return store.runs_dir / run_id / "trace.jsonl"
    return store.home / UNASSIGNED


def record(store: Store, run_id: str | None, entry: dict) -> None:
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "run_id": run_id, **entry}
    with trace_path(store, run_id).open("a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _entries(store: Store) -> list[dict]:
    files = sorted(store.runs_dir.glob("*/trace.jsonl")) + [store.home / UNASSIGNED]
    out = []
    for f in files:
        if f.exists():
            out += [json.loads(line) for line in f.read_text().splitlines() if line.strip()]
    return sorted(out, key=lambda e: e["time"])


def export(store: Store, out_dir: Path, *, include_content: bool = True) -> tuple[Path, Path]:
    """Write trace.jsonl and trace-summary.md into out_dir; return both paths."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    entries = _entries(store)
    if not include_content:
        entries = [{k: v for k, v in e.items() if k not in ("system", "user", "response")} for e in entries]
    jsonl = out_dir / "trace.jsonl"
    jsonl.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries))

    rows = store.db.execute(
        "SELECT stage, input_tokens, output_tokens, cached_tokens, reasoning_tokens, cost_usd, created_at "
        "FROM model_calls ORDER BY id").fetchall()
    by_stage: dict[str, list[float]] = defaultdict(lambda: [0, 0, 0, 0, 0, 0.0])
    for stage, tin, tout, cached, reasoning, cost, _ in rows:
        key = stage.rsplit("-", 1)[0] if stage.rsplit("-", 1)[-1].isdigit() else stage
        key = key.split(".", 1)[0]  # scenarios.2 (a batch) -> scenarios
        acc = by_stage[key]
        acc[0] += 1; acc[1] += tin; acc[2] += tout; acc[3] += cached; acc[4] += reasoning; acc[5] += cost
    total = [sum(v[i] for v in by_stage.values()) for i in range(6)]
    first = time.strftime("%Y-%m-%d %H:%M", time.localtime(rows[0][6])) if rows else "-"
    last = time.strftime("%Y-%m-%d %H:%M", time.localtime(rows[-1][6])) if rows else "-"

    lines = [
        "# EmberForge model usage trace", "",
        f"Every Muse Ember call EmberForge made, from {first} to {last}.", "",
        "| Stage | Calls | Input tokens | Cached | Output tokens | Reasoning | Cost (USD) |",
        "|---|---|---|---|---|---|---|",
        *[f"| {k} | {v[0]} | {v[1]:,} | {v[3]:,} | {v[2]:,} | {v[4]:,} | ${v[5]:.4f} |"
          for k, v in sorted(by_stage.items(), key=lambda kv: -kv[1][5])],
        f"| **Total** | **{total[0]}** | **{total[1]:,}** | **{total[3]:,}** | **{total[2]:,}** | "
        f"**{total[4]:,}** | **${total[5]:.4f}** |", "",
        f"`trace.jsonl` holds {len(entries)} call(s) "
        + ("with full prompts and responses." if include_content else "with token counts only (content removed)."),
    ]
    if len(entries) < total[0]:
        lines.append(f"{total[0] - len(entries)} early call(s) were made before full tracing existed; "
                     "they appear in the totals above with token counts only.")
    lines += ["", "Totals come from EmberForge's own ledger, using Meta's published Muse Ember prices. "
              "Meta's Usage page (dev.meta.ai/usage) is the billing record."]
    summary = out_dir / "trace-summary.md"
    summary.write_text("\n".join(lines) + "\n")
    return jsonl, summary
