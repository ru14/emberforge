"""Runs the test -> repair -> re-test -> hidden validation loop for one project.

A project folder holds:
    app/              the API (main.py exposing `app`, requirements.txt, Dockerfile)
    scenarios.json    scenario tests (see testforge/scenarios.py)
    requirements.md   optional: the original requirements, given to RepairForge
    spec.yaml         optional: the locked OpenAPI spec; adds contract tests every round

Each round's code is snapshotted. A repair that breaks a test that passed in the best
round so far, or leaves fewer tests passing, is rolled back (testforge/regression.py).
The quality gate (validation/quality_gate.py) decides the run's status.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Callable

import yaml

from . import repairforge
from .config import Settings
from .exceptions import BudgetExceeded, ContractViolation, ModelNotConfigured, PatchRejected, SandboxError
from .gateway import Gateway
from .reporting.report_generator import write_report
from .sandbox import DockerSandbox, LocalSandbox
from .quality import code_quality, test_quality
from .schemas import (CallCost, QualityEvidence, Report, RequirementsReview, RoundRecord,
                      ScenarioFile, SpecBundle, SuiteResult, TestResult)
from .store import Store
from .testforge import discover, regression, scenarios as sc
from .testforge.runner import run_suite
from .validation.contract_validator import check_running
from .validation.quality_gate import decide

Log = Callable[[str], None]
REJECTED_ATTEMPTS = 2  # rejected (never applied) repair attempts allowed per round
APP_STARTS = "the app starts"


def make_sandbox(kind: str, app_dir: Path):
    if kind == "docker":
        if not DockerSandbox.available():
            raise SandboxError("Docker is not installed or not running. Install Docker Desktop or "
                               "OrbStack, or pass --sandbox local for trusted code only.")
        return DockerSandbox(app_dir)
    if kind == "local":
        return LocalSandbox(app_dir)
    raise ValueError(f"unknown sandbox {kind!r}")


def _test_round(*, sandbox: str, app_dir: Path, run_dir: Path, round_no: int, visible: list,
                data: ScenarioFile, locked_spec: dict | None, max_examples: int,
                log: Log) -> tuple[SuiteResult, str]:
    """Start the app, run spec + scenario (+ contract) tests, return (results, server log).

    If the app does not start, the round still returns results: one failing test, "the app
    starts", carrying the start-up error. For a repaired app, every previously passing test then
    counts as broken, so the repair is rolled back and the next attempt sees the error.
    """
    box = make_sandbox(sandbox, app_dir)
    try:
        try:
            base = box.start()
        except SandboxError as exc:
            message = str(exc)[-3000:]
            results = SuiteResult(suite=f"visible-{round_no}", tests=[
                TestResult(id=APP_STARTS, kind="contract", outcome="failed", message=message)])
            (run_dir / "results").mkdir(exist_ok=True)
            (run_dir / "results" / f"visible-{round_no}.json").write_text(results.model_dump_json(indent=2))
            log(f"The app did not start: {message.splitlines()[0][:160]}")
            return results, message
        live_spec = discover.fetch_spec(base)
        if round_no == 0:
            (run_dir / "live-spec.json").write_text(json.dumps(live_spec, indent=1))
            eps = discover.endpoints(live_spec)
            (run_dir / "endpoints.json").write_text(json.dumps(discover.as_dicts(eps), indent=2))
            log(f"Discovered {len(eps)} endpoints")
        results = run_suite(name=f"visible-{round_no}", base_url=base, scenarios=visible,
                            out_dir=run_dir / "results", include_schema=True,
                            auth=data.auth, max_examples=max_examples)
        if locked_spec is not None:
            results = results.model_copy(update={"tests": results.tests + check_running(locked_spec, live_spec)})
            (run_dir / "results" / f"visible-{round_no}.json").write_text(results.model_dump_json(indent=2))
        server_log = box.logs()
        (run_dir / "results" / f"visible-{round_no}-server.log").write_text(server_log)
    finally:
        box.stop()
    return results, server_log


def _evidence(*, run_dir: Path, app_dir: Path, locked_spec: dict | None, visible: list, hidden: list,
              criteria: list[str] | None, requirements_review: RequirementsReview | None) -> QualityEvidence:
    """Measured quality facts for the report. Nothing here calls the model."""
    first_draft = run_dir / "snapshots" / "round-0"
    spec = locked_spec
    if spec is None and (run_dir / "live-spec.json").exists():
        spec = json.loads((run_dir / "live-spec.json").read_text())  # hand-written project: its own spec
    criteria = criteria if criteria is not None else sorted({c for s in visible + hidden for c in s.criteria})
    return QualityEvidence(
        code_before=code_quality.analyze(first_draft) if first_draft.exists() else None,
        code_after=code_quality.analyze(app_dir),
        tests=test_quality.measure(spec, criteria, visible, hidden) if spec else None,
        requirements=requirements_review)


def run_project(project: Path, *, sandbox: str = "docker", max_rounds: int = 3,
                max_examples: int = 25, settings: Settings | None = None,
                log: Log = print) -> Report:
    """`emberforge test`: run the loop on a hand-written project folder."""
    settings = settings or Settings.from_env()
    store = Store(settings.home)
    project = Path(project).resolve()
    run_id, run_dir = store.new_run()
    log(f"Run {run_id} -> {run_dir}")
    app_dir = run_dir / "app"
    shutil.copytree(project / "app", app_dir, ignore=shutil.ignore_patterns("__pycache__"))
    data = sc.load(project / "scenarios.json")
    requirements = (project / "requirements.md").read_text() if (project / "requirements.md").exists() else ""
    locked_spec = yaml.safe_load((project / "spec.yaml").read_text()) if (project / "spec.yaml").exists() else None
    visible, hidden = sc.split(data.scenarios)
    return run_loop(store=store, gateway=Gateway(settings, store), run_id=run_id, run_dir=run_dir,
                    app_dir=app_dir, visible=visible, hidden=hidden, auth=data.auth,
                    requirements=requirements, locked_spec=locked_spec, sandbox=sandbox,
                    max_rounds=max_rounds, max_examples=max_examples, log=log)


def run_loop(*, store: Store, gateway: Gateway, run_id: str, run_dir: Path, app_dir: Path,
             visible: list, hidden: list, auth, requirements: str, locked_spec: dict | None,
             sandbox: str, max_rounds: int, max_examples: int, log: Log,
             locks_ok: Callable[[], bool] | None = None, started: float | None = None,
             criteria: list[str] | None = None,
             requirements_review: RequirementsReview | None = None,
             repair_strategy: str = "targeted", spec_bundle: SpecBundle | None = None) -> Report:
    """Test, repair with rollback, hidden validation, quality gate, report.

    locks_ok: called just before hidden validation when the scenarios are locked.
    repair_strategy: "targeted" (RepairForge edits the code) or "regenerate" (CodeForge rewrites
    main.py from the contract; needs spec_bundle). Used by the benchmark to compare the two.
    """
    if repair_strategy == "regenerate" and spec_bundle is None:
        raise ValueError("repair_strategy='regenerate' needs spec_bundle")
    started = started or time.time()
    data = ScenarioFile(auth=auth, scenarios=visible)
    (run_dir / "split.json").write_text(json.dumps(
        {"visible": [s.name for s in visible], "hidden": [s.name for s in hidden]}, indent=2))
    log(f"Scenarios: {len(visible)} visible, {len(hidden)} hidden"
        + (", plus contract tests against the locked spec" if locked_spec else ""))

    snapshots = run_dir / "snapshots"
    rounds: list[RoundRecord] = []
    notes: list[str] = []
    best_round, best, best_log = -1, SuiteResult(suite="none"), ""
    rejected = ""
    for round_no in range(max_rounds + 1):
        results, server_log = _test_round(sandbox=sandbox, app_dir=app_dir, run_dir=run_dir,
                                          round_no=round_no, visible=visible, data=data,
                                          locked_spec=locked_spec, max_examples=max_examples, log=log)
        record = RoundRecord(round=round_no, passed=results.passed, total=results.total)
        if best_round < 0:
            best_round, best, best_log = round_no, results, server_log
            regression.snapshot(app_dir, snapshots / f"round-{round_no}")
            log(f"Round {round_no}: visible {results.passed}/{results.total} passed")
        else:
            cmp = regression.compare(best, results)
            record.fixed, record.regressed = cmp.fixed, cmp.regressed
            if cmp.keep:
                best_round, best, best_log = round_no, results, server_log
                regression.snapshot(app_dir, snapshots / f"round-{round_no}")
                rejected = ""
                if cmp.regressed:  # kept as a clear net gain: make sure the next repair restores these
                    messages = {f"[{t.kind}] {t.id}": t.message for t in results.tests}
                    rejected = ("Your previous repair was kept because it fixed far more than it broke, but "
                                "these tests passed before it and fail now; fix them too:\n"
                                + "\n".join(f"- {l}: {messages.get(l, '').strip()[:300]}" for l in cmp.regressed[:8]))
                    notes.append(f"Repair {round_no} was kept as a net gain (fixed {len(cmp.fixed)}, "
                                 f"broke {len(cmp.regressed)}).")
                log(f"Round {round_no}: visible {results.passed}/{results.total} passed "
                    f"(fixed {len(cmp.fixed)}, broke {len(cmp.regressed)})")
            else:
                regression.restore(snapshots / f"round-{best_round}", app_dir)
                record.rolled_back = True
                start_failure = next((t for t in results.tests if t.id == APP_STARTS and t.failed), None)
                messages = {f"[{t.kind}] {t.id}": t.message for t in results.tests}
                broke = [f"- {label}: {messages.get(label, '').strip()[:400]}" for label in cmp.regressed[:8]] \
                    or [f"- fewer tests passing ({cmp.passed_after} vs {cmp.passed_before})"]
                rejected = ("Your previous repair attempt was rolled back because it broke tests that "
                            "passed before it:\n" + "\n".join(broke) + "\nThe code below is the version "
                            "from before that attempt. Fix the failures without breaking these.")
                if start_failure is not None:
                    rejected = ("Your previous repair attempt was rolled back because the app no longer "
                                "started:\n" + start_failure.message[-1500:] + "\nThe code below is the "
                                "version from before that attempt, which starts. Fix the failures without "
                                "breaking start-up.")
                notes.append(f"Repair {round_no} was rolled back: it broke {len(cmp.regressed)} "
                             f"passing test(s); round {best_round}'s code was restored.")
                log(f"Round {round_no}: visible {results.passed}/{results.total} passed, but it broke "
                    f"{len(cmp.regressed)} -> rolled back to round {best_round}")
        rounds.append(record)
        if best.failed == 0 or round_no == max_rounds:
            break
        fix = None
        try:
            for attempt in range(1, REJECTED_ATTEMPTS + 1):
                try:
                    if repair_strategy == "regenerate":
                        from .codeforge import regenerate
                        fix = regenerate(gateway, run_id=run_id, app_dir=app_dir, bundle=spec_bundle,
                                         results=best, round_no=round_no + 1, server_log=best_log,
                                         rejected=rejected)
                    else:
                        fix = repairforge.repair(gateway, run_id=run_id, app_dir=app_dir,
                                                 requirements=requirements, results=best,
                                                 round_no=round_no + 1, server_log=best_log, rejected=rejected)
                    break
                except (PatchRejected, ContractViolation) as exc:
                    # Nothing was applied, so the code is unchanged: ask again, saying why.
                    notes.append(f"Repair {round_no + 1} attempt {attempt} was rejected before it was "
                                 f"applied: {str(exc).splitlines()[0][:200]}")
                    log(notes[-1])
                    rejected = (f"Your previous repair attempt was rejected before it was applied, because "
                                f"{exc}. Keep to the rules and try again.")
        except (ModelNotConfigured, BudgetExceeded) as exc:
            notes.append(f"Repair stopped before round {round_no + 1}: {exc}")
            log(notes[-1])
            break
        if fix is None:
            notes.append(f"Repair stopped: {REJECTED_ATTEMPTS} attempts in a row were rejected.")
            break
        (run_dir / f"patch-{round_no + 1}.diff").write_text(fix.diff)
        record.repair = fix.explanation
        log(f"Repair {round_no + 1} applied: {fix.explanation[:120]}")

    lock_state = None
    if locks_ok is not None:
        lock_state = locks_ok()
        if not lock_state:
            notes.append("The locked scenario files changed; hidden validation was skipped.")
    hidden_results = SuiteResult(suite="hidden")
    if hidden and lock_state is not False:
        box = make_sandbox(sandbox, app_dir)  # app_dir holds the best round's code
        try:
            try:
                base = box.start()
            except SandboxError as exc:  # e.g. a first draft that never started: every hidden test fails
                hidden_results = SuiteResult(suite="hidden", tests=[
                    TestResult(id=s.name, kind="scenario", outcome="failed",
                               message=f"the app did not start: {str(exc).splitlines()[0][:200]}") for s in hidden])
                base = None
            if base is not None:
                hidden_results = run_suite(name="hidden", base_url=base, scenarios=hidden,
                                           out_dir=run_dir / "results", include_schema=False)
        finally:
            box.stop()
        log(f"Hidden validation: {hidden_results.passed}/{hidden_results.total} passed")

    gate = decide(visible=best, hidden=hidden_results, locks_ok=lock_state,
                  contract_checked=locked_spec is not None)
    quality = _evidence(run_dir=run_dir, app_dir=app_dir, locked_spec=locked_spec, visible=visible,
                        hidden=hidden, criteria=criteria, requirements_review=requirements_review)
    report = Report(
        run_id=run_id,
        status=gate.status,
        sandbox=sandbox,
        seconds=round(time.time() - started, 1),
        rounds=rounds,
        visible=best.tally(),
        hidden=hidden_results.tally(),
        cost=CallCost(**store.run_cost(run_id)),
        cost_by_stage=store.stage_costs(run_id),
        final_app=str(app_dir),
        budget_remaining_usd=round(gateway.guard.remaining(), 4),
        notes=notes,
        reasons=gate.reasons,
        best_round=best_round,
        contract_checked=locked_spec is not None,
        failing_tests=best.failures() + hidden_results.failures(),
        quality=quality,
    )
    md = write_report(report, run_dir)
    store.finish_run(run_id, gate.status, report.model_dump(mode="json",
                                                            include={"status", "visible", "hidden", "cost"}))
    log(f"Status: {gate.status}. Report: {md}")
    return report
