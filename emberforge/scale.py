"""`emberforge scale`: build many APIs in one go and report verified count, cost and time.

For the hackathon's "Scale the Real World" theme: Muse Ember is cheap enough to run the whole
pipeline (spec, locked tests, code, sandboxed tests, repair, hidden tests) on dozens of APIs.

1. Requirements: Muse Ember writes one short requirements document per business domain (one
   call each), saved under examples/requirements/scale/ and marked as model-written.
2. Builds: `emberforge build` on each, a few at a time, each in its own sandbox, with a spending
   cap checked before every new build starts.
3. Results: results.jsonl as each build finishes, and results.md generated from it.
"""
from __future__ import annotations

import json
import re
import statistics
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Callable

from .config import Settings
from .gateway import Gateway
from .store import Store

Log = Callable[[str], None]
PROMPTS = Path(__file__).parent / "prompts"
SCALE_DIR = Path(__file__).resolve().parents[1] / "examples" / "requirements" / "scale"
PROVENANCE = "<!-- Written by Muse Ember for the EmberForge scale run; not a customer document. -->"

DOMAINS = [
    "dental clinic appointment slots", "gym class bookings with capacity", "food bank parcel pickups",
    "car rental fleet", "bike repair shop job tickets", "school lunch pre-orders", "pet adoption shelter",
    "community garden plot leases", "coworking desk reservations", "museum exhibit catalogue",
    "public library room bookings", "yoga studio memberships", "plumbing service call-outs",
    "farmers market vendor stalls", "tool lending library", "event ticket allocation",
    "conference talk proposals", "volunteer shift sign-ups", "parking permit issuing",
    "recipe box for a cafe", "laundromat machine queue", "tutoring session bookings",
    "warehouse pallet locations", "IT help desk tickets", "employee leave requests",
    "restaurant table reservations", "vaccination clinic queue", "kindergarten waitlist",
    "sports league fixtures", "lost and found office", "craft brewery batch log",
    "music lesson scheduling", "hotel housekeeping tasks", "bakery custom cake orders",
    "small fleet vehicle maintenance log", "camping site reservations", "language exchange meetups",
    "print shop job queue", "student club membership", "rental equipment returns",
]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50]


def write_requirements(gateway: Gateway, domains: list[str], out_dir: Path = SCALE_DIR,
                       *, reuse: bool = True, log: Log = print) -> list[Path]:
    """One requirements file per domain (skipped if it exists and reuse is on)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    system = (PROMPTS / "requirements.md").read_text()
    paths = []
    for domain in domains:
        path = out_dir / f"{slug(domain)}.md"
        if reuse and path.exists():
            paths.append(path)
            continue
        text = gateway.chat(run_id=None, stage="requirements", system=system,
                            user=f"The business: {domain}.", max_tokens=4000).strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        if len(text) < 200 or "/" not in text:
            log(f"  skipped {domain}: the requirements came back too short")
            continue
        path.write_text(f"{PROVENANCE}\n\n{text}\n")
        paths.append(path)
        log(f"  wrote {path.name}")
    return paths


def _result_row(report, path: Path, run_dir: Path) -> dict:
    q = report.quality
    reqs = q.requirements if q else None
    counts = reqs.counts() if reqs and reqs.checklist else {}
    first = report.rounds[0] if report.rounds else None
    criteria = run_dir / "criteria.json"
    return {
        "api": path.stem, "run_id": report.run_id, "status": report.status,
        "failed_stage": report.failed_stage,
        "first_visible": [first.passed, first.total] if first else None,
        "final_visible": [report.visible.passed, report.visible.total],
        "hidden": [report.hidden.passed, report.hidden.total],
        "repairs": report.repair_rounds_used, "rollbacks": report.rollbacks,
        "criteria": len(json.loads(criteria.read_text())) if criteria.exists() else None,
        "areas_specified": counts.get("specified"),
        "cost_usd": report.cost.cost_usd, "calls": report.cost.calls, "seconds": report.seconds,
    }


def run_scale(paths: list[Path], *, out_dir: Path, settings: Settings | None = None, workers: int = 3,
              sandbox: str = "docker", max_rounds: int = 3, max_examples: int = 15, max_cost: float = 1.5,
              log: Log = print, build_fn=None) -> Path:
    """Build every requirements file, `workers` at a time; stop starting new builds at max_cost."""
    from .build import build as default_build

    build_fn = build_fn or default_build
    settings = settings or Settings.from_env()
    store = Store(settings.home)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl = out_dir / "results.jsonl"
    started, spent_at_start = time.time(), store.total_spent()
    meta = {"started": time.strftime("%Y-%m-%d %H:%M %Z"), "model": settings.model, "apis": len(paths),
            "workers": workers, "repair_rounds": max_rounds, "max_cost_usd": max_cost, "sandbox": sandbox}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    lock = threading.Lock()

    def one(path: Path) -> dict:
        try:
            report = build_fn(path, settings=settings, sandbox=sandbox, max_rounds=max_rounds,
                              max_examples=max_examples, log=lambda m: None, author="scale-run",
                              project=path.stem)
            row = _result_row(report, path, settings.home / "runs" / report.run_id)
        except Exception as exc:  # one API failing must not stop the others
            row = {"api": path.stem, "status": "failing", "failed_stage": "build",
                   "error": f"{type(exc).__name__}: {str(exc)[:300]}", "cost_usd": 0.0}
        with lock:
            with jsonl.open("a") as f:
                f.write(json.dumps(row) + "\n")
        log(f"  {row['api']:40} {row['status']:12} ${row.get('cost_usd', 0):.4f}")
        return row

    queue = list(paths)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        running: set = set()
        stopped = False
        while queue or running:
            while queue and len(running) < workers and not stopped:
                if store.total_spent() - spent_at_start >= max_cost:
                    log(f"Spending cap ${max_cost:.2f} reached; no new builds started.")
                    stopped = True
                    break
                running.add(pool.submit(one, queue.pop(0)))
            if not running:
                break
            done, running = wait(running, return_when=FIRST_COMPLETED)
    meta["wall_seconds"] = round(time.time() - started, 1)
    meta["not_started"] = len(queue)
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    return write_results(out_dir)


def write_results(out_dir: Path) -> Path:
    """results.md from results.jsonl and meta.json. Never edit by hand."""
    out_dir = Path(out_dir)
    meta = json.loads((out_dir / "meta.json").read_text())
    rows = [json.loads(l) for l in (out_dir / "results.jsonl").read_text().splitlines() if l.strip()]
    verified = [r for r in rows if r["status"] == "verified"]
    total = sum(r.get("cost_usd", 0) for r in rows)
    firsts = [r["first_visible"][0] / r["first_visible"][1] for r in rows
              if r.get("first_visible") and r["first_visible"][1]]
    hidden = [r["hidden"][0] / r["hidden"][1] for r in rows if r.get("hidden") and r["hidden"][1]]
    secs = [r["seconds"] for r in rows if r.get("seconds")]
    lines = [
        "# EmberForge scale run", "",
        "_Generated by `emberforge scale` from real runs. Do not edit by hand._", "",
        f"Started {meta['started']} · model `{meta['model']}` · {meta['workers']} builds at a time · "
        f"up to {meta['repair_rounds']} repair rounds · {meta['sandbox']} sandbox", "",
        "Requirements were written by Muse Ember for this run, one per business domain "
        "(examples/requirements/scale/); each build then ran the full pipeline.", "",
        "## Summary", "",
        "| Measure | Value |", "|---|---|",
        f"| APIs built | {len(rows)}" + (f" ({meta['not_started']} not started: spending cap)" if meta.get("not_started") else "") + " |",
        f"| **Verified** | **{len(verified)} of {len(rows)}** |",
        f"| Total model cost | ${total:.4f} |",
        f"| Cost per verified API | " + (f"${total / len(verified):.4f}" if verified else "-") + " |",
        f"| Wall-clock time | {meta.get('wall_seconds', 0) / 60:.0f} min |",
        f"| Median time per build | {statistics.median(secs):.0f} s |" if secs else "| Median time per build | - |",
        f"| Median first-draft pass rate | {statistics.median(firsts):.0%} |" if firsts else "| Median first-draft pass rate | - |",
        f"| Mean hidden-test pass rate | {statistics.mean(hidden):.0%} |" if hidden else "| Mean hidden-test pass rate | - |",
        f"| Repairs / rollbacks | {sum(r.get('repairs') or 0 for r in rows)} / {sum(r.get('rollbacks') or 0 for r in rows)} |",
        "", "## Per API", "",
        "| API | Status | First draft | Final visible | Hidden | Repairs | Areas specified | Cost | Time |",
        "|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["api"]):
        if not r.get("final_visible"):
            lines.append(f"| {r['api']} | failing ({r.get('failed_stage') or '-'}) | - | - | - | - | - | "
                         f"${r.get('cost_usd', 0):.4f} | - |")
            continue
        fv, v, h = r.get("first_visible") or [0, 0], r["final_visible"], r["hidden"]
        lines.append(f"| {r['api']} | {r['status']}{' (' + r['failed_stage'] + ')' if r.get('failed_stage') else ''} | "
                     f"{fv[0]}/{fv[1]} | {v[0]}/{v[1]} | {h[0]}/{h[1]} | {r.get('repairs') or 0} | "
                     f"{r.get('areas_specified') if r.get('areas_specified') is not None else '-'}/9 | "
                     f"${r.get('cost_usd', 0):.4f} | {r.get('seconds') or 0:.0f} s |")
    md = out_dir / "results.md"
    md.write_text("\n".join(lines) + "\n")
    return md
