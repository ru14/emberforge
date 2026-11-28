"""Runs the test -> repair -> re-test -> hidden validation loop for one project.

A project folder holds:
    app/              the API (main.py exposing `app`, requirements.txt, Dockerfile)
    scenarios.json    scenario tests (see testforge/scenarios.py)
    requirements.md   optional: the original requirements, given to RepairForge
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Callable

from . import repairforge
from .config import Settings
from .gateway import BudgetExceeded, Gateway, ModelNotConfigured
from .sandbox import DockerSandbox, LocalSandbox, SandboxError
from .store import Store
from .testforge import discover, scenarios as sc
from .testforge.runner import run_suite

Log = Callable[[str], None]


def make_sandbox(kind: str, app_dir: Path):
    if kind == "docker":
        if not DockerSandbox.available():
            raise SandboxError("Docker is not installed or not running. Install Docker Desktop or "
                               "OrbStack, or pass --sandbox local for trusted code only.")
        return DockerSandbox(app_dir)
    if kind == "local":
        return LocalSandbox(app_dir)
    raise ValueError(f"unknown sandbox {kind!r}")


def run_project(project: Path, *, sandbox: str = "docker", max_rounds: int = 3,
                max_examples: int = 25, settings: Settings | None = None,
                log: Log = print) -> dict:
    settings = settings or Settings.from_env()
    store = Store(settings.home)
    gateway = Gateway(settings, store)
    project = Path(project).resolve()
    run_id, run_dir = store.new_run()
    started = time.time()
    log(f"Run {run_id} -> {run_dir}")

    app_dir = run_dir / "app"
    shutil.copytree(project / "app", app_dir, ignore=shutil.ignore_patterns("__pycache__"))
    data = sc.load(project / "scenarios.json")
    requirements = (project / "requirements.md").read_text() if (project / "requirements.md").exists() else ""
    visible, hidden = sc.split(data["scenarios"])
    (run_dir / "split.json").write_text(json.dumps(
        {"visible": [s["name"] for s in visible], "hidden": [s["name"] for s in hidden]}, indent=2))
    log(f"Scenarios: {len(visible)} visible, {len(hidden)} hidden")

    rounds: list[dict] = []
    notes: list[str] = []
    results: dict = {}
    for round_no in range(max_rounds + 1):
        box = make_sandbox(sandbox, app_dir)
        try:
            base = box.start()
            if round_no == 0:
                eps = discover.endpoints(discover.fetch_spec(base))
                (run_dir / "endpoints.json").write_text(json.dumps(discover.as_dicts(eps), indent=2))
                log(f"Discovered {len(eps)} endpoints")
            results = run_suite(name=f"visible-{round_no}", base_url=base, scenarios=visible,
                                out_dir=run_dir / "results", include_schema=True,
                                auth=data.get("auth"), max_examples=max_examples)
        finally:
            box.stop()
        log(f"Round {round_no}: visible {results['passed']}/{results['total']} passed")
        rounds.append({"round": round_no, "passed": results["passed"], "total": results["total"]})
        if results["failed"] == 0 or round_no == max_rounds:
            break
        try:
            fix = repairforge.repair(gateway, run_id=run_id, app_dir=app_dir,
                                     requirements=requirements, results=results, round_no=round_no + 1)
        except (ModelNotConfigured, BudgetExceeded, repairforge.PatchRejected, ValueError) as exc:
            notes.append(f"Repair stopped before round {round_no + 1}: {exc}")
            log(notes[-1])
            break
        (run_dir / f"patch-{round_no + 1}.diff").write_text(fix["diff"])
        rounds[-1]["repair"] = fix["explanation"]
        log(f"Repair {round_no + 1} applied: {fix['explanation'][:120]}")

    hidden_results = {"total": 0, "passed": 0, "failed": 0, "pass_rate": 0.0, "tests": []}
    if hidden:
        box = make_sandbox(sandbox, app_dir)
        try:
            base = box.start()
            hidden_results = run_suite(name="hidden", base_url=base, scenarios=hidden,
                                       out_dir=run_dir / "results", include_schema=False)
        finally:
            box.stop()
        log(f"Hidden validation: {hidden_results['passed']}/{hidden_results['total']} passed")

    status = ("verified" if results["failed"] == 0 and hidden_results["failed"] == 0
              else "visible-only" if results["failed"] == 0 else "failing")
    report = {
        "run_id": run_id,
        "status": status,
        "sandbox": sandbox,
        "seconds": round(time.time() - started, 1),
        "rounds": rounds,
        "repair_rounds_used": sum("repair" in r for r in rounds),
        "visible": {k: results[k] for k in ("total", "passed", "failed", "pass_rate")},
        "hidden": {k: hidden_results[k] for k in ("total", "passed", "failed", "pass_rate")},
        "initial_visible_pass_rate": round(rounds[0]["passed"] / rounds[0]["total"], 4) if rounds[0]["total"] else 0.0,
        "cost": store.run_cost(run_id),
        "budget_remaining_usd": round(gateway.guard.remaining(), 4),
        "notes": notes,
        "failing_tests": [t for t in results["tests"] + hidden_results["tests"]
                          if t["outcome"] in ("failed", "error")],
    }
    (run_dir / "report.json").write_text(json.dumps(report, indent=2))
    (run_dir / "report.md").write_text(render_markdown(report))
    store.finish_run(run_id, status, {k: report[k] for k in ("status", "visible", "hidden", "cost")})
    log(f"Status: {status}. Report: {run_dir / 'report.md'}")
    return report


def render_markdown(r: dict) -> str:
    lines = [
        f"# EmberForge run {r['run_id']}", "",
        f"**Status:** {r['status']}  ",
        f"**Sandbox:** {r['sandbox']}  ",
        f"**Time:** {r['seconds']} s", "",
        "| Metric | Value |", "|---|---|",
        f"| Visible pass rate before repair | {r['initial_visible_pass_rate']:.0%} |",
        f"| Visible pass rate after repair | {r['visible']['pass_rate']:.0%} ({r['visible']['passed']}/{r['visible']['total']}) |",
        f"| Hidden pass rate | {r['hidden']['pass_rate']:.0%} ({r['hidden']['passed']}/{r['hidden']['total']}) |",
        f"| Repair rounds | {r['repair_rounds_used']} |",
        f"| Model calls | {r['cost']['calls']} |",
        f"| Cost | ${r['cost']['cost_usd']:.4f} |",
        f"| Budget left | ${r['budget_remaining_usd']:.2f} |", "",
    ]
    if r["notes"]:
        lines += ["## Notes", *[f"- {n}" for n in r["notes"]], ""]
    if r["failing_tests"]:
        lines += ["## Failing tests", ""]
        for t in r["failing_tests"]:
            first = t["message"].strip().splitlines()[0] if t["message"].strip() else ""
            lines.append(f"- `{t['kind']}` {t['id']}: {first[:200]}")
    return "\n".join(lines) + "\n"
