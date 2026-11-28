"""Command line: `emberforge test <project>` and `emberforge budget`."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import Settings
from .sandbox import SandboxError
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

    sub.add_parser("budget", help="show spending against the budget")
    args = p.parse_args(argv)

    settings = Settings.from_env()
    if args.cmd == "budget":
        spent = Store(settings.home).total_spent()
        print(f"Spent ${spent:.4f} of ${settings.budget_usd:.2f}; ${settings.budget_usd - spent:.4f} left.")
        return 0

    if args.sandbox == "local" and not args.unsafe_local:
        p.error("--sandbox local runs code without isolation; add --unsafe-local for code you trust")
    from .orchestrator import run_project
    try:
        report = run_project(args.project, sandbox=args.sandbox, max_rounds=args.max_rounds,
                             max_examples=args.max_examples, settings=settings)
    except SandboxError as exc:
        print(f"Sandbox error: {exc}", file=sys.stderr)
        return 2
    return 0 if report["status"] == "verified" else 1


if __name__ == "__main__":
    sys.exit(main())
