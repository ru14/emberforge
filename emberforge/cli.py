"""Command line: `emberforge spec`, `emberforge test` and `emberforge budget`."""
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

    sub.add_parser("budget", help="show spending against the budget")
    args = p.parse_args(argv)

    settings = Settings.from_env()
    if args.cmd == "budget":
        spent = Store(settings.home).total_spent()
        print(f"Spent ${spent:.4f} of ${settings.budget_usd:.2f}; ${settings.budget_usd - spent:.4f} left.")
        return 0

    if args.cmd == "spec":
        return _spec(args.requirements, settings)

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


if __name__ == "__main__":
    sys.exit(main())
