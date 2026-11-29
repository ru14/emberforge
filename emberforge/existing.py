"""`emberforge check`: test an API your team already wrote, from its requirements. No Postman.

1. The app runs in the same locked-down sandbox as generated code (a Dockerfile from the fixed
   template is added to a copy if the app has none).
2. Its own OpenAPI document is read, so the tests target the real endpoints and fields.
3. Muse Ember writes acceptance criteria from the requirements against that API, then the
   scenarios, which are split visible/hidden and locked, exactly as in `build`.
4. Everything runs: spec tests, scenarios and hidden tests, with code quality, coverage and the
   requirements checklist in the report.

The team's folder is never modified: EmberForge works on a copy. With repair_rounds > 0,
RepairForge may fix the copy, and the report shows each change as a diff for a person to review.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Callable

from .config import Settings
from .exceptions import EmberForgeError, SandboxError, ScenariosTampered
from .gateway import Gateway
from .orchestrator import make_sandbox, run_loop
from .reporting.report_generator import write_report
from .schemas import (AuthHeader, CallCost, Report, RequirementsReview, Tally,
                      complete_checklist)
from .specforge import _parse_criteria, load_requirements, save_spec
from .store import Store
from .testforge import discover
from .testforge.scenariogen import generate_scenarios, load_locked, lock_scenarios, verify_locks
from .validation.contract_validator import check_document, operations

PROMPTS = Path(__file__).parent / "prompts"
TEMPLATE = Path(__file__).parent / "templates" / "fastapi"
Log = Callable[[str], None]


def parse_tokens(pairs: list[str]) -> dict[str, str]:
    """["alice=abc", "bob=Bearer xyz"] -> {"alice": "Bearer abc", "bob": "Bearer xyz"}."""
    tokens = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep or not name.strip() or not value.strip():
            raise ValueError(f"--token needs NAME=TOKEN, got {pair!r}")
        value = value.strip()
        tokens[name.strip()] = value if value.lower().startswith("bearer ") else f"Bearer {value}"
    return tokens


def _users_instructions(tokens: dict[str, str]) -> str:
    if not tokens:
        return ("This is an existing API. If it requires a login, use the test users exactly as the "
                "requirements describe them.")
    lines = "\n".join(f'- {name}: "Authorization": "{value}"' for name, value in tokens.items())
    return ("This is an existing API with its own fixed test users. Use exactly these and no others "
            "(this overrides the per-scenario users described above; keep everything else apart by "
            f"giving each scenario its own names and values):\n{lines}\n"
            '- An invalid token: "Bearer not-a-test-token". A missing token: no Authorization header.')


def check_existing(app_source: Path, requirements_path: Path, *, settings: Settings | None = None,
                   tokens: dict[str, str] | None = None, sandbox: str = "docker", repair_rounds: int = 0,
                   max_examples: int = 15, log: Log = print, author: str | None = None,
                   project: str | None = None) -> Report:
    from .build import default_author

    settings = settings or Settings.from_env()
    store = Store(settings.home)
    gateway = Gateway(settings, store)
    tokens = tokens or {}
    app_source = Path(app_source).resolve()
    if not (app_source / "main.py").exists():
        raise FileNotFoundError(f"{app_source} has no main.py (the app must expose `app` in main.py)")
    requirements = load_requirements(requirements_path)
    run_id, run_dir = store.new_run()
    store.tag_run(run_id, author=author or default_author(), project=project or app_source.name, kind="check")
    started = time.time()
    log(f"Check {run_id} -> {run_dir}")
    (run_dir / "requirements.md").write_text(requirements.text + "\n")

    app_dir = run_dir / "app"  # a copy: the team's folder is never touched
    shutil.copytree(app_source, app_dir, ignore=shutil.ignore_patterns("__pycache__", ".venv", "*.pyc"))
    for name in ("Dockerfile", "requirements.txt"):
        if not (app_dir / name).exists():
            shutil.copy2(TEMPLATE / name, app_dir / name)

    stage = "read the app"
    try:
        box = make_sandbox(sandbox, app_dir)
        try:
            live = discover.fetch_spec(box.start())
        finally:
            box.stop()
        (run_dir / "spec.yaml").write_text(json.dumps(live, indent=1))  # the app's own contract
        doc_check = check_document(live)
        log(f"The app exposes {len(list(operations(live)))} endpoints"
            + (f" ({len(doc_check.problems)} notes on its OpenAPI document)" if doc_check.problems else ""))

        stage = "criteria"
        reqs = f"Requirements:\n\n{requirements.text}"
        bundle, crit_check = gateway.ask_checked(
            run_id=run_id, stage="criteria", label="SpecForge (criteria)",
            system=(PROMPTS / "criteria.md").read_text(),
            user=f"{reqs}\n\nOpenAPI contract (from the existing app):\n{json.dumps(live, indent=1)}",
            parse=_parse_criteria(live), max_tokens=16000)
        save_spec(bundle, crit_check, run_dir)
        log(f"Criteria: {len(bundle.criteria)} from the requirements")

        stage = "scenarios"
        auth = AuthHeader(header="Authorization", value=next(iter(tokens.values()))) if tokens else None
        sfile = generate_scenarios(gateway, run_id=run_id, bundle=bundle, extra=_users_instructions(tokens), auth=auth)
        lock_scenarios(store, run_id, run_dir, sfile)
        visible, hidden = load_locked(store, run_id, run_dir)
        log(f"Scenarios: {len(visible.scenarios)} visible, {len(hidden.scenarios)} hidden, locked")
    except (EmberForgeError, SandboxError) as exc:
        log(f"Stopped at {stage}: {exc}")
        report = Report(run_id=run_id, status="failing", sandbox=sandbox, seconds=round(time.time() - started, 1),
                        rounds=[], visible=Tally(), hidden=Tally(), cost=CallCost(**store.run_cost(run_id)),
                        cost_by_stage=store.stage_costs(run_id), budget_remaining_usd=round(gateway.guard.remaining(), 4),
                        reasons=[f"The check stopped at the {stage} stage: {type(exc).__name__}."], notes=[str(exc)[:1000]])
        write_report(report, run_dir)
        store.finish_run(run_id, "failing", {"stage": stage})
        return report

    def locks_ok() -> bool:
        try:
            verify_locks(store, run_id, run_dir)
            return True
        except ScenariosTampered:
            return False

    report = run_loop(store=store, gateway=gateway, run_id=run_id, run_dir=run_dir, app_dir=app_dir,
                      visible=visible.scenarios, hidden=hidden.scenarios, auth=visible.auth,
                      requirements=requirements.text, locked_spec=live, sandbox=sandbox,
                      max_rounds=repair_rounds, max_examples=max_examples, log=log, locks_ok=locks_ok,
                      started=started, criteria=[c.id for c in bundle.criteria],
                      requirements_review=RequirementsReview(assumptions=bundle.assumptions, gaps=bundle.gaps,
                                                             checklist=complete_checklist(bundle.requirements_check)))
    if repair_rounds:
        log(f"Suggested changes (applied only to the copy in {app_dir}): see patch-*.diff in {run_dir}")
    return report
