"""Mutation testing: do the locked tests catch small, realistic bugs?

A verified app's code is changed in one small place at a time (a "mutant"): a check removed,
a comparison flipped, a limit moved by one, + swapped for -, a list emptied, an error code
changed. Each mutant runs in the Docker sandbox against every locked scenario, visible and
hidden. If any test fails, the mutant was caught; if all pass, it survived, and the surviving
change shows exactly what the tests do not check.

Deterministic, no model calls. Mutations are made on the syntax tree and written back with
ast.unparse, and every mutant passes the same code checks as model-written code.
"""
from __future__ import annotations

import ast
import difflib
import hashlib
import json
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from ..validation.code_validator import check_code

COMPARE_FLIPS = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.GtE, ast.GtE: ast.Lt, ast.Gt: ast.LtE,
                 ast.LtE: ast.Gt, ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
# Loosen a limit by one: the value just outside the old limit is now accepted.
LIMIT_SHIFTS = {"max_length": 1, "le": 1, "lt": 1, "min_length": -1, "ge": -1, "gt": -1}
ERROR_CODES = {401, 403, 404, 409, 422}
OPERATORS = ("remove check", "flip comparison", "shift limit", "swap + and -", "empty list", "change error code")


@dataclass(frozen=True)
class Site:
    operator: str
    index: int      # position among this operator's sites, in tree walk order
    line: int
    description: str


@dataclass
class MutantResult:
    operator: str
    line: int
    description: str
    outcome: str            # caught / survived / crashed (would not start) / invalid (failed code checks)
    failing_tests: list[str] = field(default_factory=list)
    diff: str = ""


def _status_arg(call: ast.Call) -> ast.Constant | None:
    name = call.func.id if isinstance(call.func, ast.Name) else call.func.attr if isinstance(call.func, ast.Attribute) else ""
    if name != "HTTPException":
        return None
    node = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == "status_code"), None)
    return node if isinstance(node, ast.Constant) and node.value in ERROR_CODES else None


def _name_of(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _response_only_models(tree: ast.AST) -> set[str]:
    """Model classes used as a route's response_model but never as a request parameter.

    Limits on these only shape responses, so loosening them changes nothing a client can send:
    such mutants are equivalent and would only add noise.
    """
    classes = {n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
    in_responses: set[str] = set()
    in_requests: set[str] = set()
    for fn in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        for dec in fn.decorator_list:
            if isinstance(dec, ast.Call):
                for kw in dec.keywords:
                    if kw.arg == "response_model":
                        in_responses |= _name_of(kw.value) & classes
        for arg in fn.args.args + fn.args.kwonlyargs:
            if arg.annotation is not None:
                in_requests |= _name_of(arg.annotation) & classes
    return in_responses - in_requests


def _candidates(tree: ast.AST):
    """Yield (operator, node, description) for every place a mutation can be made."""
    skip: set[int] = set()
    output_only = _response_only_models(tree)
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name in output_only):
        skip |= {id(n) for n in ast.walk(cls)}
    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.If) and len(node.body) == 1 and isinstance(node.body[0], ast.Raise) and not node.orelse:
            yield "remove check", node, f"remove the check `if {ast.unparse(node.test)[:60]}: raise ...`"
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in COMPARE_FLIPS:
            yield "flip comparison", node, f"flip `{ast.unparse(node)[:60]}`"
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg in LIMIT_SHIFTS and isinstance(kw.value, ast.Constant) \
                        and isinstance(kw.value.value, int) and not isinstance(kw.value.value, bool):
                    yield "shift limit", kw, f"`{kw.arg}={kw.value.value}` -> {kw.value.value + LIMIT_SHIFTS[kw.arg]}"
            if _status_arg(node) is not None and _status_arg(node).value != 400:
                yield "change error code", node, f"HTTPException {_status_arg(node).value} -> 400"
        if isinstance(node, (ast.BinOp, ast.AugAssign)) and isinstance(node.op, (ast.Add, ast.Sub)):
            sign = "+" if isinstance(node.op, ast.Add) else "-"
            yield "swap + and -", node, f"swap {sign} in `{ast.unparse(node)[:60]}`"
        if isinstance(node, ast.Return) and isinstance(node.value, ast.ListComp):
            yield "empty list", node, f"return [] instead of `{ast.unparse(node.value)[:50]}`"


def find_sites(source: str) -> list[Site]:
    counts: dict[str, int] = {}
    sites = []
    for op, node, desc in _candidates(ast.parse(source)):
        sites.append(Site(op, counts.get(op, 0), getattr(node, "lineno", 0), desc))
        counts[op] = counts.get(op, 0) + 1
    return sites


def apply_mutation(source: str, site: Site) -> str:
    tree = ast.parse(source)
    seen = -1
    for op, node, _ in _candidates(tree):
        if op != site.operator:
            continue
        seen += 1
        if seen != site.index:
            continue
        if op == "remove check":
            node.body = [ast.Pass()]
        elif op == "flip comparison":
            node.ops = [COMPARE_FLIPS[type(node.ops[0])]()]
        elif op == "shift limit":
            node.value = ast.Constant(node.value.value + LIMIT_SHIFTS[node.arg])
        elif op == "change error code":
            _status_arg(node).value = 400
        elif op == "swap + and -":
            node.op = ast.Sub() if isinstance(node.op, ast.Add) else ast.Add()
        elif op == "empty list":
            node.value = ast.List(elts=[], ctx=ast.Load())
        return ast.unparse(ast.fix_missing_locations(tree)) + "\n"
    raise ValueError(f"site not found: {site}")


def choose_sites(sites: list[Site], limit: int) -> list[Site]:
    """Up to `limit` sites, spread across operators, in a fixed order (no randomness)."""
    by_op = {op: sorted((s for s in sites if s.operator == op),
                        key=lambda s: hashlib.sha256(f"{s.operator}{s.index}".encode()).digest()) for op in OPERATORS}
    chosen: list[Site] = []
    while len(chosen) < limit and any(by_op.values()):
        for op in OPERATORS:
            if by_op[op] and len(chosen) < limit:
                chosen.append(by_op[op].pop(0))
    return sorted(chosen, key=lambda s: (s.line, s.operator))


RunTests = Callable[[Path], tuple[bool, list[str]]]  # app_dir -> (started, failing test ids)


def run_mutants(app_dir: Path, work_dir: Path, run_tests: RunTests, *, limit: int = 12,
                log: Callable[[str], None] = print) -> dict:
    """Mutate main.py in app_dir up to `limit` times and run the tests on each mutant."""
    source = (Path(app_dir) / "main.py").read_text()
    # Mutants are written with ast.unparse, which also re-formats quotes and spacing; diffing
    # against the re-formatted original shows only the mutation itself.
    reference = ast.unparse(ast.parse(source)) + "\n"
    started = time.time()
    baseline_started, baseline_failures = run_tests(Path(app_dir))
    if not baseline_started or baseline_failures:
        return {"error": "the unmutated app does not pass its own tests, so mutation results would be "
                         "meaningless", "baseline_failures": baseline_failures}
    sites = find_sites(source)
    results: list[MutantResult] = []
    for n, site in enumerate(choose_sites(sites, limit), 1):
        mutated = apply_mutation(source, site)
        diff = "".join(difflib.unified_diff(reference.splitlines(True), mutated.splitlines(True),
                                            "main.py", "main.py (mutant)", n=0))
        result = MutantResult(site.operator, site.line, site.description, "invalid", diff=diff)
        if mutated == source or check_code(mutated, require_app=True):
            results.append(result)  # no-op or would be rejected by the code checks: not run
            continue
        mutant_dir = Path(work_dir) / f"mutant-{n:02d}"
        if mutant_dir.exists():
            shutil.rmtree(mutant_dir)
        shutil.copytree(app_dir, mutant_dir, ignore=shutil.ignore_patterns("__pycache__"))
        (mutant_dir / "main.py").write_text(mutated)
        ok, failing = run_tests(mutant_dir)
        result.outcome = "crashed" if not ok else ("caught" if failing else "survived")
        result.failing_tests = failing[:10]
        results.append(result)
        log(f"  mutant {n:2d} line {site.line:3d} {site.operator:17} {result.outcome}")
    ran = [r for r in results if r.outcome in ("caught", "survived")]
    caught = sum(r.outcome == "caught" for r in ran)
    return {
        "sites_found": len(sites), "mutants": len(results), "caught": caught,
        "survived": sum(r.outcome == "survived" for r in ran),
        "crashed": sum(r.outcome == "crashed" for r in results),
        "invalid": sum(r.outcome == "invalid" for r in results),
        "score": round(caught / len(ran), 4) if ran else None,
        "seconds": round(time.time() - started, 1),
        "results": [asdict(r) for r in results],
    }


def render_markdown(summary: dict, run_id: str) -> str:
    if "error" in summary:
        return f"# Mutation testing, run {run_id}\n\nNot run: {summary['error']}.\n"
    score = "not measured" if summary["score"] is None else f"{summary['score']:.0%}"
    lines = [f"# Mutation testing, run {run_id}", "",
             f"**Mutation score: {score}** ({summary['caught']} of {summary['caught'] + summary['survived']} "
             "mutants caught by the locked scenarios, visible and hidden)", "",
             f"{summary['sites_found']} places could be mutated (limits on response-only models are skipped as "
             f"equivalent); {summary['mutants']} mutants were made "
             f"({summary['crashed']} would not start, {summary['invalid']} failed the code checks and were not run). "
             f"Took {summary['seconds']} s.", "",
             "| Line | Mutation | Result | Caught by |", "|---|---|---|---|"]
    for r in summary["results"]:
        by = ", ".join(r["failing_tests"][:3]) + (" ..." if len(r["failing_tests"]) > 3 else "")
        lines.append(f"| {r['line']} | {r['description'].replace('|', '/')} | {r['outcome']} | {by.replace('|', '/')} |")
    survivors = [r for r in summary["results"] if r["outcome"] == "survived"]
    if survivors:
        lines += ["", "## Surviving mutants", "",
                  "Each is either a gap in the tests or an equivalent mutant: a change that cannot "
                  "alter behaviour because other code already enforces the same rule. Review each one; "
                  "only the first kind is a gap.", ""]
        for r in survivors:
            lines += [f"Line {r['line']}: {r['description']}", "```diff", r["diff"].strip(), "```", ""]
    return "\n".join(lines) + "\n"


def write(summary: dict, out_dir: Path, run_id: str) -> Path:
    (Path(out_dir) / "mutation.json").write_text(json.dumps(summary, indent=2))
    md = Path(out_dir) / "mutation.md"
    md.write_text(render_markdown(summary, run_id))
    return md


def mutate_run(run_dir: Path, *, sandbox: str = "docker", limit: int = 12,
               log: Callable[[str], None] = print) -> Path:
    """Mutation-test a finished run's reported code against its locked scenarios."""
    from ..exceptions import SandboxError
    from ..orchestrator import make_sandbox
    from ..schemas import ScenarioFile
    from ..testforge.runner import run_suite

    run_dir = Path(run_dir)
    app_dir = run_dir / "final" if (run_dir / "final").exists() else run_dir / "app"
    files = [run_dir / "scenarios.visible.json", run_dir / "scenarios.hidden.json"]
    if not all(f.exists() for f in files):
        raise FileNotFoundError(f"{run_dir} has no locked scenarios (it must be a `build` run)")
    scenarios = [s for f in files for s in ScenarioFile.model_validate_json(f.read_text()).scenarios]
    work = run_dir / "mutation"
    work.mkdir(exist_ok=True)

    def run_tests(target: Path) -> tuple[bool, list[str]]:
        box = make_sandbox(sandbox, target)
        try:
            try:
                base = box.start()
            except SandboxError:
                return False, []
            results = run_suite(name=f"{target.name}", base_url=base, scenarios=scenarios,
                                out_dir=work / "results", include_schema=False)
            return True, [t.id for t in results.failures()]
        finally:
            box.stop()

    log(f"Mutation testing {app_dir} against {len(scenarios)} locked scenarios")
    summary = run_mutants(app_dir, work, run_tests, limit=limit, log=log)
    return write(summary, run_dir, run_dir.name)
