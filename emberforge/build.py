"""`emberforge build`: plain-English requirements -> a verified API, in one run.

    requirements.md
      -> SpecForge        OpenAPI spec + acceptance criteria, checked without the model
      -> scenarios        written from the contract only, split visible/hidden, locked
      -> CodeForge        main.py; Dockerfile and packages from the fixed template
      -> test loop        Docker sandbox; spec, scenario and contract tests; repairs with
                          rollback; hidden validation after the lock check
      -> quality gate     verified / visible-only / failing, with reasons
      -> final/           the reported code, ready to use

Every model call is billed to this one run, so its report shows the whole cost.
"""
from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Callable

from .codeforge import generate_code, write_app
from .reader import is_document, read_requirements
from .config import Settings
from .exceptions import EmberForgeError, ScenariosTampered
from .gateway import Gateway
from .orchestrator import run_loop
from .reporting.report_generator import write_report
from .schemas import complete_checklist, CallCost, Report, RequirementsReview, Tally
from .specforge import generate_spec, load_requirements, save_spec
from .store import Store
from .validation.contract_validator import operations
from .testforge.scenariogen import generate_scenarios, load_locked, lock_scenarios, verify_locks

Log = Callable[[str], None]


def _stopped(store: Store, gateway: Gateway, run_id: str, run_dir: Path, stage: str,
             error: Exception, started: float, sandbox: str) -> Report:
    """Report for a build that stopped before its tests could finish."""
    report = Report(
        run_id=run_id, status="failing", sandbox=sandbox, seconds=round(time.time() - started, 1),
        rounds=[], visible=Tally(), hidden=Tally(), cost=CallCost(**store.run_cost(run_id)),
        cost_by_stage=store.stage_costs(run_id),
        budget_remaining_usd=round(gateway.guard.remaining(), 4), failed_stage=stage,
        reasons=[f"The build stopped at the {stage} stage: {type(error).__name__}."],
        notes=[str(error)])
    write_report(report, run_dir)
    store.finish_run(run_id, "failing", {"status": "failing", "failed_stage": stage, "error": str(error)[:500]})
    return report


def default_author() -> str:
    """The person running the build: git's user.name if set, else the login name. Stays local."""
    import getpass
    import subprocess
    try:
        name = subprocess.run(["git", "config", "user.name"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        name = ""
    return name or getpass.getuser()


def build(requirements_path: Path, *, settings: Settings | None = None, sandbox: str = "docker",
          max_rounds: int = 3, max_examples: int = 25, log: Log = print,
          author: str | None = None, project: str | None = None) -> Report:
    settings = settings or Settings.from_env()
    store = Store(settings.home)
    gateway = Gateway(settings, store)
    source = Path(requirements_path)
    from_document = is_document(source)
    requirements = None if from_document else load_requirements(source)
    run_id, run_dir = store.new_run()
    store.tag_run(run_id, author=author or default_author(), project=project or source.stem, kind="build")
    started = time.time()
    log(f"Build {run_id} -> {run_dir}")

    stage = "read" if from_document else "spec"
    try:
        if from_document:  # a photo, screenshot or PDF: Muse Ember reads it first
            shutil.copy2(source, run_dir / f"requirements-source{source.suffix.lower()}")
            requirements = read_requirements(gateway, run_id=run_id, path=source)
            log(f"Read {len(requirements.text):,} characters of requirements from {source.name}")
            stage = "spec"
        (run_dir / "requirements.md").write_text(requirements.text + "\n")

        bundle, check = generate_spec(gateway, run_id=run_id, requirements=requirements)
        save_spec(bundle, check, run_dir)
        log(f"Spec: {len(list(operations(bundle.openapi)))} endpoints, {len(bundle.criteria)} acceptance criteria"
            + (f" ({len(check.warnings)} warning(s))" if check.warnings else ""))

        stage = "scenarios"
        sfile = generate_scenarios(gateway, run_id=run_id, bundle=bundle)
        lock_scenarios(store, run_id, run_dir, sfile)
        visible, hidden = load_locked(store, run_id, run_dir)
        log("Scenarios: written from the contract and locked")

        stage = "code"
        code = generate_code(gateway, run_id=run_id, bundle=bundle)
        app_dir = write_app(run_dir, code)
        log(f"Code: {code.main_py.count(chr(10)) + 1} lines of main.py")
    except EmberForgeError as exc:
        log(f"Stopped at {stage}: {exc}")
        return _stopped(store, gateway, run_id, run_dir, stage, exc, started, sandbox)

    def locks_ok() -> bool:
        try:
            verify_locks(store, run_id, run_dir)
            return True
        except ScenariosTampered:
            return False

    try:
        report = run_loop(store=store, gateway=gateway, run_id=run_id, run_dir=run_dir, app_dir=app_dir,
                          visible=visible.scenarios, hidden=hidden.scenarios, auth=visible.auth,
                          requirements=requirements.text, locked_spec=bundle.openapi, sandbox=sandbox,
                          max_rounds=max_rounds, max_examples=max_examples, log=log,
                          locks_ok=locks_ok, started=started,
                          criteria=[c.id for c in bundle.criteria],
                          requirements_review=RequirementsReview(assumptions=bundle.assumptions, gaps=bundle.gaps,
                                                              checklist=complete_checklist(bundle.requirements_check)))
    except EmberForgeError as exc:  # e.g. the sandbox could not start
        log(f"Stopped at test: {exc}")
        return _stopped(store, gateway, run_id, run_dir, "test", exc, started, sandbox)

    final = run_dir / "final"
    shutil.copytree(app_dir, final, ignore=shutil.ignore_patterns("__pycache__"))
    report = report.model_copy(update={"final_app": str(final)})
    write_report(report, run_dir)
    return report
