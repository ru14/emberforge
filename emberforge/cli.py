"""Command line: `emberforge build`, plus the single stages `spec`, `scenarios`, `code` and `test`,
and `trace`, `ping`, `budget` and `cleanup`."""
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

    b = sub.add_parser("build", help="requirements -> spec -> locked tests -> code -> tested, repaired, verified API")
    b.add_argument("requirements", type=Path,
                   help="plain-English requirements: Markdown, or an image or PDF Muse Ember reads first")
    b.add_argument("--sandbox", choices=["docker", "local"], default="docker")
    b.add_argument("--unsafe-local", action="store_true",
                   help="required with --sandbox local: runs model-written code without isolation")
    b.add_argument("--max-rounds", type=int, default=3)
    b.add_argument("--max-examples", type=int, default=25, help="Schemathesis examples per endpoint")
    b.add_argument("--author", help="who is running this build (default: git user.name)")
    b.add_argument("--project", help="project name for the team report (default: the requirements file name)")

    t = sub.add_parser("test", help="test a project, repair failures, then run hidden validation")
    t.add_argument("project", type=Path, help="folder with app/ and scenarios.json")
    t.add_argument("--sandbox", choices=["docker", "local"], default="docker")
    t.add_argument("--unsafe-local", action="store_true",
                   help="required with --sandbox local: runs the app on this machine without isolation")
    t.add_argument("--max-rounds", type=int, default=3)
    t.add_argument("--max-examples", type=int, default=25, help="Schemathesis examples per endpoint")

    rd = sub.add_parser("read", help="read the requirements in an image, PDF or audio file and print them as Markdown")
    rd.add_argument("file", type=Path, help="a .png, .jpg, .webp, .gif, .pdf, .wav or .mp3")

    sp = sub.add_parser("spec", help="turn a requirements file into an OpenAPI spec and acceptance criteria")
    sp.add_argument("requirements", type=Path, help="Markdown file of plain-English requirements")

    sc = sub.add_parser("scenarios", help="write and lock acceptance scenarios for a spec run")
    sc.add_argument("run_id", help="a run made by `emberforge spec` (its folder holds spec.yaml)")

    co = sub.add_parser("code", help="write the app for a spec run with CodeForge")
    co.add_argument("run_id", help="a run made by `emberforge spec` (its folder holds spec.yaml)")

    sub.add_parser("budget", help="show spending against the budget")

    be = sub.add_parser("bench", help="compare one-shot, full regeneration and targeted repair across APIs")
    be.add_argument("apis", nargs="*", help="requirement names in examples/requirements (default: all ten) or .md paths")
    be.add_argument("--out", type=Path, default=None, help="results folder (default: bench/results/<timestamp>)")
    be.add_argument("--rounds", type=int, default=3, help="repair rounds for the two repairing approaches")
    be.add_argument("--max-examples", type=int, default=15, help="Schemathesis examples per endpoint")
    be.add_argument("--max-cost", type=float, default=2.0, help="stop before the next API once this much is spent")

    sv = sub.add_parser("serve", help="run a build's API in the sandbox and open its interactive /docs page")
    sv.add_argument("run_id", help="a run made by `emberforge build`")
    sv.add_argument("--minutes", type=float, default=30, help="stop after this many minutes")
    sv.add_argument("--sandbox", choices=["docker", "local"], default="docker")
    sv.add_argument("--unsafe-local", action="store_true", help="required with --sandbox local")

    sg = sub.add_parser("suggest-tests", help="write the tests a build run is missing, and check they catch its surviving mutants")
    sg.add_argument("run_id", help="a build run (run `emberforge mutate` on it first to include surviving mutants)")
    sg.add_argument("--sandbox", choices=["docker", "local"], default="docker")
    sg.add_argument("--unsafe-local", action="store_true", help="required with --sandbox local")

    co2 = sub.add_parser("coach", help="before building: what the requirements are missing, and what to add")
    co2.add_argument("requirements", type=Path, help="the requirements file to review")

    ck = sub.add_parser("check", help="test an API your team already wrote, from its requirements (no Postman)")
    ck.add_argument("app", type=Path, help="the app folder (main.py exposing `app`; Dockerfile optional)")
    ck.add_argument("requirements", type=Path, help="requirements file for that app")
    ck.add_argument("--token", action="append", default=[], metavar="NAME=TOKEN",
                    help="a test login the app accepts, e.g. --token alice=abc123 (repeatable)")
    ck.add_argument("--repair", type=int, default=0, metavar="ROUNDS",
                    help="let RepairForge suggest fixes on a copy (your folder is never changed)")
    ck.add_argument("--sandbox", choices=["docker", "local"], default="docker")
    ck.add_argument("--unsafe-local", action="store_true", help="required with --sandbox local")
    ck.add_argument("--max-examples", type=int, default=15)

    sc = sub.add_parser("scale", help="write requirements for many domains and build them all; report verified count, cost, time")
    sc.add_argument("--count", type=int, default=40, help="how many business domains (up to 40)")
    sc.add_argument("--workers", type=int, default=3, help="builds at a time")
    sc.add_argument("--max-cost", type=float, default=1.5, help="no new builds once this much is spent")
    sc.add_argument("--max-examples", type=int, default=15)
    sc.add_argument("--out", type=Path, default=None, help="results folder (default: scale/results/<timestamp>)")
    sc.add_argument("--requirements-only", action="store_true", help="write the requirements files and stop")

    tm = sub.add_parser("team", help="write team-report.html: every build by project, with requirements clarity vs outcomes")
    tm.add_argument("--out", type=Path, help="where to write it (default: .emberforge/team-report.html)")
    tm.add_argument("--include-benchmark", action="store_true", help="also include benchmark runs")

    mu = sub.add_parser("mutate", help="mutation-test a build run: do its locked tests catch small injected bugs?")
    mu.add_argument("run_id", help="a run made by `emberforge build`")
    mu.add_argument("--max", type=int, default=12, help="how many mutants to make")
    mu.add_argument("--sandbox", choices=["docker", "local"], default="docker")
    mu.add_argument("--unsafe-local", action="store_true", help="required with --sandbox local")

    tr = sub.add_parser("trace", help="export every model call as trace.jsonl plus a summary (for the submission)")
    tr.add_argument("--out", type=Path, default=Path("trace-export"), help="folder to write to")
    tr.add_argument("--no-content", action="store_true", help="leave out prompts and responses")

    sub.add_parser("ping", help="make one tiny model call to check the key and settings (costs ~$0.0001)")

    ui = sub.add_parser("studio", aliases=["ui"], help="EmberForge Studio: type, speak or upload requirements, watch the build live, read the code, try the API")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--no-browser", action="store_true", help="do not open the page automatically")

    cl = sub.add_parser("cleanup", help="remove Docker containers, networks and images left by crashed runs")
    cl.add_argument("--dry-run", action="store_true", help="list what would be removed, remove nothing")
    args = p.parse_args(argv)

    settings = Settings.from_env()
    if args.cmd == "budget":
        spent = Store(settings.home).total_spent()
        print(f"Spent ${spent:.4f} of ${settings.budget_usd:.2f}; ${settings.budget_usd - spent:.4f} left.")
        return 0

    if args.cmd == "bench":
        import time as _time

        from .bench import DEFAULT_SET, run_bench
        out = args.out or Path("bench") / "results" / _time.strftime("%Y%m%d-%H%M%S")
        run_bench(args.apis or DEFAULT_SET, out_dir=out, settings=settings, rounds=args.rounds,
                  max_examples=args.max_examples, max_cost=args.max_cost,
                  log=lambda m: print(m, flush=True))  # flush: progress shows even when redirected to a file
        print((out / "results.md").read_text())
        return 0
    if args.cmd == "serve":
        if args.sandbox == "local" and not args.unsafe_local:
            p.error("--sandbox local runs model-written code without isolation; add --unsafe-local")
        from .serve import serve
        serve(Store(settings.home).runs_dir / args.run_id, sandbox=args.sandbox, minutes=args.minutes,
              log=lambda m: print(m, flush=True))
        return 0
    if args.cmd == "suggest-tests":
        if args.sandbox == "local" and not args.unsafe_local:
            p.error("--sandbox local runs model-written code without isolation; add --unsafe-local")
        from .fixit import docker_runner, suggest
        from .gateway import Gateway
        store = Store(settings.home)
        run_dir = store.runs_dir / args.run_id
        try:
            md = suggest(Gateway(settings, store), run_dir, docker_runner(run_dir, args.sandbox),
                         log=lambda m: print(m, flush=True))
        except EmberForgeError as exc:
            print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        print(md.read_text())
        return 0
    if args.cmd == "coach":
        from . import coach
        from .gateway import Gateway
        try:
            result = coach.coach(Gateway(settings, Store(settings.home)), args.requirements)
        except EmberForgeError as exc:
            print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        report, improved = coach.write(result, args.requirements)
        print(report.read_text())
        print(f"Wrote {report} and {improved}")
        return 0
    if args.cmd == "check":
        if args.sandbox == "local" and not args.unsafe_local:
            p.error("--sandbox local runs the app without isolation; add --unsafe-local")
        from .existing import check_existing, parse_tokens
        try:
            tokens = parse_tokens(args.token)
        except ValueError as exc:
            p.error(str(exc))
        report = check_existing(args.app, args.requirements, settings=settings, tokens=tokens, sandbox=args.sandbox,
                                repair_rounds=args.repair, max_examples=args.max_examples,
                                log=lambda m: print(m, flush=True))
        print(f"\n{report.status.upper()}: " + " ".join(report.reasons))
        for t in report.failing_tests[:15]:
            print(f"  failing [{t.kind}] {t.id}: {(t.message.strip().splitlines() or [''])[0][:140]}")
        print(f"Cost: ${report.cost.cost_usd:.4f}. Report: {Path(settings.home) / 'runs' / report.run_id / 'report.html'}")
        return 0 if report.status == "verified" else 1
    if args.cmd == "scale":
        import time as _time

        from .gateway import Gateway
        from .scale import DOMAINS, run_scale, write_requirements
        log = lambda m: print(m, flush=True)  # noqa: E731
        print("Writing requirements...", flush=True)
        paths = write_requirements(Gateway(settings, Store(settings.home)), DOMAINS[:args.count], log=log)
        if args.requirements_only:
            print(f"{len(paths)} requirements files ready.")
            return 0
        out = args.out or Path("scale") / "results" / _time.strftime("%Y%m%d-%H%M%S")
        print(f"Building {len(paths)} APIs, {args.workers} at a time...", flush=True)
        md = run_scale(paths, out_dir=out, settings=settings, workers=args.workers, max_cost=args.max_cost,
                       max_examples=args.max_examples, log=log)
        print(md.read_text())
        return 0
    if args.cmd in ("studio", "ui"):
        from .ui import serve_ui
        serve_ui(settings, port=args.port, open_browser=not args.no_browser)
        return 0
    if args.cmd == "team":
        from .reporting.team_report import collect, write
        store = Store(settings.home)
        out = write(store, args.out, include_benchmark=args.include_benchmark)
        rows = collect(store, include_benchmark=args.include_benchmark)
        print(f"{len(rows)} builds, {sum(r.status == 'verified' for r in rows)} verified, "
              f"{len({r.project for r in rows})} projects -> {out}")
        return 0
    if args.cmd == "mutate":
        if args.sandbox == "local" and not args.unsafe_local:
            p.error("--sandbox local runs model-written code without isolation; add --unsafe-local")
        from .quality.mutation import mutate_run
        md = mutate_run(Store(settings.home).runs_dir / args.run_id, sandbox=args.sandbox, limit=args.max,
                        log=lambda m: print(m, flush=True))
        print(md.read_text())
        return 0
    if args.cmd == "trace":
        from . import trace
        jsonl, summary = trace.export(Store(settings.home), args.out, include_content=not args.no_content)
        print(summary.read_text())
        print(f"Wrote {jsonl} and {summary}")
        return 0
    if args.cmd == "ping":
        return _ping(settings)
    if args.cmd == "cleanup":
        return _cleanup(args.dry_run)
    if args.cmd == "read":
        from .gateway import Gateway
        from .reader import read_requirements
        store = Store(settings.home)
        try:
            reqs = read_requirements(Gateway(settings, store), run_id=None, path=args.file)
        except (EmberForgeError, ValueError) as exc:
            print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        print(reqs.text)
        return 0
    if args.cmd == "spec":
        return _spec(args.requirements, settings)
    if args.cmd == "scenarios":
        return _scenarios(args.run_id, settings)
    if args.cmd == "code":
        return _code(args.run_id, settings)

    if args.cmd == "build":
        if args.sandbox == "local" and not args.unsafe_local:
            p.error("--sandbox local runs model-written code without isolation; add --unsafe-local to accept that")
        from .build import build
        report = build(args.requirements, settings=settings, sandbox=args.sandbox,
                       max_rounds=args.max_rounds, max_examples=args.max_examples,
                       log=lambda m: print(m, flush=True), author=args.author, project=args.project)
        print(f"\n{report.status.upper()}: " + " ".join(report.reasons))
        print(f"Cost: ${report.cost.cost_usd:.4f} over {report.cost.calls} model call(s)")
        if report.final_app:
            print(f"Final code: {report.final_app}")
        return 0 if report.status == "verified" else 1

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


def _ping(settings: Settings) -> int:
    """One tiny call. If the API rejects an optional parameter, retry without it and say so."""
    import dataclasses

    import httpx

    from .gateway import Gateway

    if not settings.model_configured:
        print("No API key: add EMBER_API_KEY=... to .env (see .env.example).", file=sys.stderr)
        return 2
    store = Store(settings.home)
    attempts = [settings]
    if settings.json_mode != "none":
        attempts.append(dataclasses.replace(settings, json_mode="none"))
    if settings.reasoning_effort:
        attempts.append(dataclasses.replace(attempts[-1], reasoning_effort=""))
    for s in attempts:
        try:
            answer = Gateway(s, store).chat_json(
                run_id=None, stage="ping", system="Reply with JSON only.",
                user='Return exactly {"ok": true}', max_tokens=400)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):
                print(f"The API rejected the key ({exc.response.status_code}). Check EMBER_API_KEY in .env.",
                      file=sys.stderr)
                return 1
            if exc.response.status_code != 400:
                print(f"Model API error: {exc}", file=sys.stderr)
                return 1
            print(f"Rejected with json_mode={s.json_mode!r}, reasoning_effort={s.reasoning_effort!r}: "
                  f"{exc.response.text[:300]}")
            continue
        except ValueError as exc:
            print(f"Reply was not JSON ({exc}); trying without optional parameters.")
            continue
        row = store.db.execute("SELECT input_tokens, output_tokens, cached_tokens, reasoning_tokens, cost_usd "
                               "FROM model_calls ORDER BY id DESC LIMIT 1").fetchone()
        print(f"OK: {s.model} replied {answer}")
        print(f"Tokens: {row[0]} in ({row[2]} cached), {row[1]} out ({row[3]} reasoning). Cost ${row[4]:.6f}")
        if s is not settings:
            print("Put these in .env so every call uses them:")
            if s.json_mode != settings.json_mode:
                print(f"  EMBER_JSON_MODE={s.json_mode}")
            if s.reasoning_effort != settings.reasoning_effort:
                print("  EMBER_REASONING_EFFORT=   (leave empty)")
        return 0
    print("Every attempt was rejected; see the messages above.", file=sys.stderr)
    return 1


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


def _load_spec_run(store: Store, run_id: str):
    import json

    import yaml

    from .schemas import SpecBundle

    run_dir = store.runs_dir / run_id
    if not (run_dir / "spec.yaml").exists():
        return run_dir, None
    return run_dir, SpecBundle(openapi=yaml.safe_load((run_dir / "spec.yaml").read_text()),
                               criteria=json.loads((run_dir / "criteria.json").read_text()))


def _code(run_id: str, settings: Settings) -> int:
    from .codeforge import generate_code, write_app
    from .gateway import Gateway

    store = Store(settings.home)
    run_dir, bundle = _load_spec_run(store, run_id)
    if bundle is None:
        print(f"No spec.yaml in {run_dir}; run `emberforge spec` first.", file=sys.stderr)
        return 2
    before = store.run_cost(run_id)["cost_usd"]
    try:
        code = generate_code(Gateway(settings, store), run_id=run_id, bundle=bundle)
    except EmberForgeError as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    app_dir = write_app(run_dir, code)
    lines = code.main_py.count("\n") + 1
    print(f"App: {lines} lines -> {app_dir / 'main.py'}")
    print(f"Cost: ${store.run_cost(run_id)['cost_usd'] - before:.4f}")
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
