"""Command line: `emberforge spec`, `scenarios`, `test`, `budget` and `cleanup`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import Settings
from .exceptions import EmberForgeError, SandboxError
from .store import Store


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="emberforge")
    sub = p.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("test", help="test a project, repair failures, then run hidden validation")
    t.add_argument("project", type=Path, help="folder with app/ and scenarios.json")
    t.add_argument("--sandbox", choices=["docker", "local"], default="docker")
    t.add_argument("--unsafe-local", action="store_true",
                   help="required with --sandbox local: runs the app on this machine without isolation")
    t.add_argument("--max-rounds", type=int, default=3)
    t.add_argument("--max-examples", type=int, default=25, help="Schemathesis examples per endpoint")

    sp = sub.add_parser("spec", help="turn a requirements file into an OpenAPI spec and acceptance criteria")
    sp.add_argument("requirements", type=Path, help="Markdown file of plain-English requirements")

    sc = sub.add_parser("scenarios", help="write and lock acceptance scenarios for a spec run")
    sc.add_argument("run_id", help="a run made by `emberforge spec` (its folder holds spec.yaml)")

    sub.add_parser("budget", help="show spending against the budget")

    cl = sub.add_parser("cleanup", help="remove Docker containers, networks and images left by crashed runs")
    cl.add_argument("--dry-run", action="store_true", help="list what would be removed, remove nothing")
    args = p.parse_args(argv)

    settings = Settings.from_env()
    if args.cmd == "budget":
        spent = Store(settings.home).total_spent()
        print(f"Spent ${spent:.4f} of ${settings.budget_usd:.2f}; ${settings.budget_usd - spent:.4f} left.")
        return 0

    if args.cmd == "cleanup":
        return _cleanup(args.dry_run)
    if args.cmd == "spec":
        return _spec(args.requirements, settings)
    if args.cmd == "scenarios":
        return _scenarios(args.run_id, settings)

    if args.sandbox == "local" and not args.unsafe_local:
        p.error("--sandbox local runs code without isolation; add --unsafe-local for code you trust")
    from .orchestrator import run_project
    try:
        report = run_project(args.project, sandbox=args.sandbox, max_rounds=args.max_rounds,
                             max_examples=args.max_examples, settings=settings)
    except SandboxError as exc:
        print(f"Sandbox error: {exc}", file=sys.stderr)
        return 2
    return 0 if report.status == "verified" else 1


def _cleanup(dry_run: bool) -> int:
    from . import cleanup
    from .sandbox import DockerSandbox

    if not DockerSandbox.available():
        print("Docker is not installed or not running; nothing to clean up.", file=sys.stderr)
        return 2
    found = cleanup.leftovers()
    if not found:
        print("No leftovers: nothing to remove.")
        return 0
    for r in found:
        print(("Would remove " if dry_run else "Removing ") + r.describe)
    if dry_run:
        return 0
    errors = cleanup.remove(found)
    for e in errors:
        print(e, file=sys.stderr)
    print(f"Removed {len(found) - len(errors)} of {len(found)}.")
    return 1 if errors else 0


def _spec(requirements: Path, settings: Settings) -> int:
    from .gateway import Gateway
    from .specforge import generate_spec, load_requirements, save_spec
    from .validation.contract_validator import operations

    store = Store(settings.home)
    run_id, run_dir = store.new_run()
    try:
        bundle, check = generate_spec(Gateway(settings, store), run_id=run_id,
                                      requirements=load_requirements(requirements))
    except EmberForgeError as exc:
        store.finish_run(run_id, "failing", {"stage": "spec", "error": str(exc)})
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    save_spec(bundle, check, run_dir)
    cost = store.run_cost(run_id)
    store.finish_run(run_id, "spec-only", {"stage": "spec", "cost": cost})
    n_ops = len(list(operations(bundle.openapi)))
    print(f"Spec: {n_ops} operations, {len(bundle.criteria)} acceptance criteria -> {run_dir}")
    for w in check.warnings:
        print(f"  warning: {w}")
    print(f"Cost: ${cost['cost_usd']:.4f} over {cost['calls']} call(s)")
    return 0


def _scenarios(run_id: str, settings: Settings) -> int:
    import json

    import yaml

    from .gateway import Gateway
    from .schemas import SpecBundle
    from .testforge.scenariogen import generate_scenarios, lock_scenarios

    store = Store(settings.home)
    run_dir = store.runs_dir / run_id
    if not (run_dir / "spec.yaml").exists():
        print(f"No spec.yaml in {run_dir}; run `emberforge spec` first.", file=sys.stderr)
        return 2
    bundle = SpecBundle(openapi=yaml.safe_load((run_dir / "spec.yaml").read_text()),
                        criteria=json.loads((run_dir / "criteria.json").read_text()))
    before = store.run_cost(run_id)["cost_usd"]
    try:
        sfile = generate_scenarios(Gateway(settings, store), run_id=run_id, bundle=bundle)
        visible, hidden = lock_scenarios(store, run_id, run_dir, sfile)
    except (EmberForgeError, ValueError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    n_vis = len(json.loads(visible.read_text())["scenarios"])
    n_hid = len(json.loads(hidden.read_text())["scenarios"])
    print(f"Scenarios: {n_vis} visible, {n_hid} hidden, locked in {run_dir}")
    print(f"Cost: ${store.run_cost(run_id)['cost_usd'] - before:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
