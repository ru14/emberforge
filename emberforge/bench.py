"""`emberforge bench`: compare three ways of getting from a first draft to a working API.

For each requirements file, the spec, the locked scenarios and the first draft are made ONCE,
then three approaches start from that same draft and are judged by the same locked tests:

  one-shot            the first draft as it is, no repair
  full regeneration   on failure, CodeForge rewrites main.py from the contract (told which tests
                      failed, never shown its previous code)
  targeted repair     on failure, RepairForge edits the existing code (EmberForge's approach)

Both repairing approaches get the same rounds, rollback and hidden validation, so the only
difference is how a fix is made. Results are appended to results.jsonl as each one finishes;
results.md is generated from that file and never written by hand.
"""
from __future__ import annotations

import json
import shutil
import statistics
import time
from pathlib import Path
from typing import Callable

from .codeforge import generate_code, write_app
from .config import Settings
from .exceptions import EmberForgeError, ScenariosTampered
from .gateway import Gateway
from .orchestrator import run_loop
from .schemas import complete_checklist, RequirementsReview
from .specforge import generate_spec, load_requirements, save_spec
from .store import Store
from .testforge.scenariogen import generate_scenarios, load_locked, lock_scenarios, verify_locks

Log = Callable[[str], None]

REQUIREMENTS = Path(__file__).resolve().parents[1] / "examples" / "requirements"
DEFAULT_SET = ["todo", "students", "bookstore", "inventory", "expenses", "library",
               "appointments", "hotel", "orders", "rbac"]
APPROACHES = [("one-shot", 0, "targeted"), ("full regeneration", None, "regenerate"),
              ("targeted repair", None, "targeted")]


def _tokens(store: Store, run_id: str) -> dict:
    tin, tout, cached, reasoning = store.db.execute(
        "SELECT COALESCE(SUM(input_tokens),0), COALESCE(SUM(output_tokens),0), COALESCE(SUM(cached_tokens),0),"
        " COALESCE(SUM(reasoning_tokens),0) FROM model_calls WHERE run_id = ?", (run_id,)).fetchone()
    return {"input": tin, "output": tout, "cached": cached, "reasoning": reasoning}


def _prepare(path: Path, store: Store, gateway: Gateway, log: Log) -> dict:
    """Spec, locked scenarios and first draft for one requirements file (shared by approaches)."""
    run_id, run_dir = store.new_run()
    store.tag_run(run_id, author="benchmark", project=Path(path).stem, kind="bench:shared")
    started = time.time()
    stage = "spec"
    requirements = load_requirements(path)
    try:
        bundle, check = generate_spec(gateway, run_id=run_id, requirements=requirements)
        save_spec(bundle, check, run_dir)
        stage = "scenarios"
        lock_scenarios(store, run_id, run_dir, generate_scenarios(gateway, run_id=run_id, bundle=bundle))
        visible, hidden = load_locked(store, run_id, run_dir)
        stage = "code"
        write_app(run_dir, generate_code(gateway, run_id=run_id, bundle=bundle))
    except EmberForgeError as exc:
        store.finish_run(run_id, "failing", {"bench_stage": stage, "error": str(exc)[:500]})
        return {"run_id": run_id, "failed_stage": stage, "error": str(exc)[:300],
                "cost_usd": store.run_cost(run_id)["cost_usd"], "seconds": round(time.time() - started, 1)}
    store.finish_run(run_id, "prepared", {"bench": "shared draft"})
    log(f"  shared: {len(bundle.criteria)} criteria, {len(visible.scenarios)}+{len(hidden.scenarios)} scenarios")
    return {"run_id": run_id, "run_dir": run_dir, "bundle": bundle, "requirements": requirements,
            "visible": visible, "hidden": hidden, "failed_stage": None,
            "cost_usd": store.run_cost(run_id)["cost_usd"], "tokens": _tokens(store, run_id),
            "seconds": round(time.time() - started, 1)}


def _approach(shared: dict, name: str, rounds: int, strategy: str, *, store: Store, gateway: Gateway,
              sandbox: str, max_examples: int, log: Log) -> dict:
    run_id, run_dir = store.new_run()
    store.tag_run(run_id, author="benchmark", project=shared["requirements"].source and Path(shared["requirements"].source).stem,
                  kind=f"bench:{name}")
    shutil.copytree(shared["run_dir"] / "app", run_dir / "app")
    base_id, base_dir = shared["run_id"], shared["run_dir"]

    def locks_ok() -> bool:
        try:
            verify_locks(store, base_id, base_dir)
            return True
        except ScenariosTampered:
            return False

    bundle = shared["bundle"]
    report = run_loop(store=store, gateway=gateway, run_id=run_id, run_dir=run_dir, app_dir=run_dir / "app",
                      visible=shared["visible"].scenarios, hidden=shared["hidden"].scenarios,
                      auth=shared["visible"].auth, requirements=shared["requirements"].text,
                      locked_spec=bundle.openapi, sandbox=sandbox, max_rounds=rounds,
                      max_examples=max_examples, log=lambda m: None, locks_ok=locks_ok,
                      criteria=[c.id for c in bundle.criteria],
                      requirements_review=RequirementsReview(assumptions=bundle.assumptions, gaps=bundle.gaps,
                                                              checklist=complete_checklist(bundle.requirements_check)),
                      repair_strategy=strategy, spec_bundle=bundle)
    q = report.quality
    result = {
        "approach": name, "run_id": run_id, "status": report.status,
        "first_visible": [report.rounds[0].passed, report.rounds[0].total] if report.rounds else [0, 0],
        "final_visible": [report.visible.passed, report.visible.total],
        "hidden": [report.hidden.passed, report.hidden.total],
        "repairs": report.repair_rounds_used, "rollbacks": report.rollbacks,
        "own_cost_usd": report.cost.cost_usd, "own_calls": report.cost.calls, "tokens": _tokens(store, run_id),
        "total_cost_usd": round(shared["cost_usd"] + report.cost.cost_usd, 6),
        "seconds": report.seconds, "total_seconds": round(shared["seconds"] + report.seconds, 1),
        "lint_after": q.code_after.lint_issues if q and q.code_after else None,
        "serious_security_after": q.code_after.serious_security_findings if q and q.code_after else None,
        "max_complexity_after": q.code_after.max_complexity if q and q.code_after else None,
    }
    log(f"  {name:18} {result['first_visible'][0]}/{result['first_visible'][1]} -> "
        f"{result['final_visible'][0]}/{result['final_visible'][1]}, hidden "
        f"{result['hidden'][0]}/{result['hidden'][1]}: {report.status} (${report.cost.cost_usd:.4f})")
    return result


def run_bench(names: list[str], *, out_dir: Path, settings: Settings | None = None, sandbox: str = "docker",
              rounds: int = 3, max_examples: int = 15, max_cost: float = 2.0, log: Log = print) -> Path:
    settings = settings or Settings.from_env()
    store = Store(settings.home)
    gateway = Gateway(settings, store)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl = out_dir / "results.jsonl"
    meta = {"started": time.strftime("%Y-%m-%d %H:%M %Z"), "model": settings.model,
            "reasoning_effort": settings.reasoning_effort or "api default", "sandbox": sandbox,
            "repair_rounds": rounds, "schemathesis_examples": max_examples}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    spent_at_start = store.total_spent()

    for name in names:
        spent = store.total_spent() - spent_at_start
        if spent >= max_cost:
            log(f"Stopping: the benchmark has spent ${spent:.4f}, at its ${max_cost:.2f} cap.")
            break
        path = Path(name) if Path(name).suffix == ".md" else REQUIREMENTS / f"{name}.md"
        domain = path.stem
        log(f"{domain}:")
        shared = _prepare(path, store, gateway, log)
        rows = []
        if shared["failed_stage"]:
            log(f"  shared stage {shared['failed_stage']} failed: {shared['error'][:120]}")
            rows = [{"approach": a, "status": "failing", "failed_stage": shared["failed_stage"],
                     "total_cost_usd": shared["cost_usd"]} for a, _, _ in APPROACHES]
        else:
            for approach, n, strategy in APPROACHES:
                try:
                    rows.append(_approach(shared, approach, rounds if n is None else n, strategy, store=store,
                                          gateway=gateway, sandbox=sandbox, max_examples=max_examples, log=log))
                except EmberForgeError as exc:
                    log(f"  {approach}: stopped ({type(exc).__name__}: {str(exc)[:100]})")
                    rows.append({"approach": approach, "status": "failing", "failed_stage": "test",
                                 "error": str(exc)[:300], "total_cost_usd": shared["cost_usd"]})
        with jsonl.open("a") as f:
            for row in rows:
                f.write(json.dumps({"domain": domain, "shared_run": shared["run_id"],
                                    "shared_cost_usd": shared["cost_usd"], "shared_tokens": shared.get("tokens"),
                                    "criteria": len(shared["bundle"].criteria) if not shared["failed_stage"] else None,
                                    "scenarios": [len(shared["visible"].scenarios), len(shared["hidden"].scenarios)]
                                    if not shared["failed_stage"] else None, **row}) + "\n")
    md = write_results(out_dir)
    log(f"Results: {md}")
    return md


def _pct(pair) -> float | None:
    return pair[0] / pair[1] if pair and pair[1] else None


def write_results(out_dir: Path) -> Path:
    """Generate results.md from results.jsonl and meta.json. Never edit results.md by hand."""
    out_dir = Path(out_dir)
    meta = json.loads((out_dir / "meta.json").read_text())
    rows = [json.loads(l) for l in (out_dir / "results.jsonl").read_text().splitlines() if l.strip()]
    domains = list(dict.fromkeys(r["domain"] for r in rows))
    shared_cost = {r["domain"]: r["shared_cost_usd"] for r in rows}

    lines = ["# EmberForge benchmark", "",
             "_Generated by `emberforge bench` from real runs. Do not edit by hand._", "",
             f"Started {meta['started']} · model `{meta['model']}` · reasoning effort {meta['reasoning_effort']} · "
             f"{meta['sandbox']} sandbox · up to {meta['repair_rounds']} repair rounds · "
             f"{meta['schemathesis_examples']} Schemathesis examples per endpoint", "",
             "Each API's spec, locked tests and first draft are shared by all three approaches; "
             "they differ only in how failures are fixed.", "",
             "## Summary", "",
             "| Approach | Verified | Mean visible pass (final) | Mean hidden pass | Repairs | Rollbacks | "
             "Repair cost | Total cost | Cost per verified API |", "|---|---|---|---|---|---|---|---|---|"]
    for approach, _, _ in APPROACHES:
        rs = [r for r in rows if r["approach"] == approach]
        ok = [r for r in rs if r["status"] == "verified"]
        vis = [p for r in rs if (p := _pct(r.get("final_visible"))) is not None]
        hid = [p for r in rs if (p := _pct(r.get("hidden"))) is not None]
        own = sum(r.get("own_cost_usd", 0) for r in rs)
        total = sum(r.get("total_cost_usd", 0) for r in rs)
        mean_vis = f"{statistics.mean(vis):.0%}" if vis else "-"
        mean_hid = f"{statistics.mean(hid):.0%}" if hid else "-"
        per_verified = f"${total / len(ok):.4f}" if ok else "-"
        lines.append(f"| {approach} | **{len(ok)}/{len(rs)}** | {mean_vis} | {mean_hid} | "
                     f"{sum(r.get('repairs', 0) for r in rs)} | {sum(r.get('rollbacks', 0) for r in rs)} | "
                     f"${own:.4f} | ${total:.4f} | {per_verified} |")
    spent = sum(shared_cost.values()) + sum(r.get("own_cost_usd", 0) for r in rows)
    lines += ["", f"Total model spend for this benchmark: **${spent:.4f}** "
              f"({len(domains)} APIs; shared spec, tests and first draft counted once per API).", "",
              "## Per API", "",
              "| API | Criteria | Scenarios (hidden) | Approach | First draft | Final visible | Hidden | Status | "
              "Repairs (rolled back) | Cost of fixes | Time |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for d in domains:
        for r in (r for r in rows if r["domain"] == d):
            sc = r.get("scenarios")
            if r.get("failed_stage") and "first_visible" not in r:
                lines.append(f"| {d} | - | - | {r['approach']} | stopped at {r['failed_stage']} | - | - | failing | - | - | - |")
                continue
            fv, v, h = r["first_visible"], r["final_visible"], r["hidden"]
            lines.append(f"| {d} | {r['criteria']} | {sc[0] + sc[1]} ({sc[1]}) | {r['approach']} | {fv[0]}/{fv[1]} | "
                         f"{v[0]}/{v[1]} | {h[0]}/{h[1]} | {r['status']} | {r['repairs']} ({r['rollbacks']}) | "
                         f"${r['own_cost_usd']:.4f} | {r['seconds']:.0f} s |")
    md = out_dir / "results.md"
    md.write_text("\n".join(lines) + "\n")
    return md
