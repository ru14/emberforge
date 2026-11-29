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
from .exceptions import BudgetExceeded, ModelNotConfigured, PatchRejected, SandboxError
from .gateway import Gateway
from .reporting.report_generator import write_report
from .sandbox import DockerSandbox, LocalSandbox
from .schemas import CallCost, Report, RoundRecord, SuiteResult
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
                log: Log = print) -> Report:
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
    visible, hidden = sc.split(data.scenarios)
    (run_dir / "split.json").write_text(json.dumps(
        {"visible": [s.name for s in visible], "hidden": [s.name for s in hidden]}, indent=2))
    log(f"Scenarios: {len(visible)} visible, {len(hidden)} hidden")

    rounds: list[RoundRecord] = []
    notes: list[str] = []
    server_log = ""
    results = SuiteResult(suite="none")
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
                                auth=data.auth, max_examples=max_examples)
            server_log = box.logs()
            (run_dir / "results" / f"visible-{round_no}-server.log").write_text(server_log)
        finally:
            box.stop()
        log(f"Round {round_no}: visible {results.passed}/{results.total} passed")
        rounds.append(RoundRecord(round=round_no, passed=results.passed, total=results.total))
        if results.failed == 0 or round_no == max_rounds:
            break
        try:
            fix = repairforge.repair(gateway, run_id=run_id, app_dir=app_dir,
                                     requirements=requirements, results=results, round_no=round_no + 1,
                                     server_log=server_log)
        except (ModelNotConfigured, BudgetExceeded, PatchRejected) as exc:
            notes.append(f"Repair stopped before round {round_no + 1}: {exc}")
            log(notes[-1])
            break
        (run_dir / f"patch-{round_no + 1}.diff").write_text(fix.diff)
        rounds[-1].repair = fix.explanation
        log(f"Repair {round_no + 1} applied: {fix.explanation[:120]}")

    hidden_results = SuiteResult(suite="hidden")
    if hidden:
        box = make_sandbox(sandbox, app_dir)
        try:
            base = box.start()
            hidden_results = run_suite(name="hidden", base_url=base, scenarios=hidden,
                                       out_dir=run_dir / "results", include_schema=False)
        finally:
            box.stop()
        log(f"Hidden validation: {hidden_results.passed}/{hidden_results.total} passed")

    # Moves to validation/quality_gate.py in step 5.
    status = ("verified" if results.failed == 0 and hidden_results.failed == 0
              else "visible-only" if results.failed == 0 else "failing")
    report = Report(
        run_id=run_id,
        status=status,
        sandbox=sandbox,
        seconds=round(time.time() - started, 1),
        rounds=rounds,
        visible=results.tally(),
        hidden=hidden_results.tally(),
        cost=CallCost(**store.run_cost(run_id)),
        budget_remaining_usd=round(gateway.guard.remaining(), 4),
        notes=notes,
        failing_tests=results.failures() + hidden_results.failures(),
    )
    md = write_report(report, run_dir)
    store.finish_run(run_id, status, report.model_dump(mode="json",
                                                       include={"status", "visible", "hidden", "cost"}))
    log(f"Status: {status}. Report: {md}")
    return report
