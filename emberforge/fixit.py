"""`emberforge suggest-tests <run id>`: write the tests a run is missing, and prove they matter.

Input: a build run's contract, criteria and locked scenarios, its coverage gaps, and any mutants
that survived `emberforge mutate`. One Muse Ember call writes new scenarios aimed at exactly
those, checked like every other scenario. Then each suggestion is run:

  - against the run's reported code: passing confirms behaviour that was untested; failing
    means the suggestion found a real bug (or is wrong, which the report makes visible);
  - against each surviving mutant: failing there means the suggestion now catches that bug.

Nothing is added to the locked tests. suggested-tests.md and suggested-scenarios.json are
written into the run folder for a person to review and adopt.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import yaml

from .gateway import Gateway
from .schemas import Scenario, ScenarioFile, SpecBundle
from .testforge.scenariogen import _parse

PROMPTS = Path(__file__).parent / "prompts"
Log = Callable[[str], None]
RunTests = Callable[[Path, list], dict]  # (app_dir, scenarios) -> {scenario name: passed?} or {} if no start


def _inputs(run_dir: Path) -> tuple[SpecBundle, list[Scenario], list[str], list[dict]]:
    spec_text = (run_dir / "spec.yaml").read_text()
    bundle = SpecBundle(openapi=yaml.safe_load(spec_text), criteria=json.loads((run_dir / "criteria.json").read_text()))
    existing = [s for f in ("scenarios.visible.json", "scenarios.hidden.json")
                for s in ScenarioFile.model_validate_json((run_dir / f).read_text()).scenarios]
    report = json.loads((run_dir / "report.json").read_text())
    gaps = ((report.get("quality") or {}).get("tests") or {}).get("gaps") or []
    survivors = []
    mutation = run_dir / "mutation.json"
    if mutation.exists():
        for n, r in enumerate(json.loads(mutation.read_text()).get("results", []), 1):
            if r["outcome"] == "survived":
                survivors.append({**r, "dir": run_dir / "mutation" / f"mutant-{n:02d}"})
    return bundle, existing, gaps, survivors


def working_logins(scenarios: list[Scenario]) -> list[str]:
    """Authorization values the run's own tests used on steps that expected success."""
    seen: list[str] = []
    for s in scenarios:
        for step in s.steps:
            codes = step.expect.status if isinstance(step.expect.status, list) else [step.expect.status]
            value = step.headers.get("Authorization")
            if value and any(c is not None and 200 <= c < 300 for c in codes) and value not in seen:
                seen.append(value)
    return seen


def suggest(gateway: Gateway, run_dir: Path, run_tests: RunTests, *, log: Log = print) -> Path:
    run_dir = Path(run_dir)
    bundle, existing, gaps, survivors = _inputs(run_dir)
    if not gaps and not survivors:
        md = run_dir / "suggested-tests.md"
        md.write_text("# Suggested tests\n\nNothing to suggest: no coverage gaps and no surviving mutants.\n")
        return md
    taken = {s.name for s in existing}
    logins = working_logins(existing)
    # Older runs (and existing apps) accept only a few fixed logins: then use exactly those.
    login_rule = ("\n\nThis app accepts only these logins; use exactly these and no others:\n"
                  + "\n".join(f'- "Authorization": "{v}"' for v in logins)) if 0 < len(logins) <= 4 else ""
    user = ("OpenAPI contract:\n" + json.dumps(bundle.openapi, indent=1)
            + "\n\nAcceptance criteria:\n" + "\n".join(f"- {c.id}: {c.text}" for c in bundle.criteria)
            + "\n\nExisting test names:\n" + "\n".join(f"- {n}" for n in sorted(taken))
            + ("\n\nCoverage gaps:\n" + "\n".join(f"- {g}" for g in gaps) if gaps else "")
            + ("\n\nSurviving mutants:\n" + "\n\n".join(f"Line {m['line']}: {m['description']}\n{m['diff']}"
                                                       for m in survivors) if survivors else "")
            + login_rule)
    sfile = gateway.ask_checked(run_id=run_dir.name, stage="suggest", label="Test suggestions",
                                system=(PROMPTS / "fixit.md").read_text(), user=user,
                                parse=_parse(bundle, required=set(), taken=taken), max_tokens=12000)
    suggestions = [s for s in sfile.scenarios if s.name.startswith("suggested: ")][:8]
    (run_dir / "suggested-scenarios.json").write_text(
        json.dumps([s.model_dump(mode="json", by_alias=True, exclude_unset=True) for s in suggestions], indent=2))
    log(f"{len(suggestions)} suggested scenarios; running them against the code and the surviving mutants")

    app_dir = run_dir / "final" if (run_dir / "final").exists() else run_dir / "app"
    on_code = run_tests(app_dir, suggestions)
    on_mutants = {m["line"]: run_tests(m["dir"], suggestions) for m in survivors if m["dir"].exists()}

    lines = ["# Suggested tests", "",
             f"{len(suggestions)} new scenarios written by Muse Ember for {len(gaps)} coverage gap(s) and "
             f"{len(survivors)} surviving mutant(s). They are **not** added to the locked tests; review them in "
             "`suggested-scenarios.json` and adopt the ones you agree with.", "",
             "| Suggested scenario | On the reported code | Catches surviving mutant |", "|---|---|---|"]
    for s in suggestions:
        code = on_code.get(s.name)
        code_txt = "app did not start" if not on_code else ("passes (confirms untested behaviour)" if code
                                                            else "**fails: possible bug, review**")
        # A suggestion catches a mutant only if it passes on the real code and fails on the mutant.
        kills = [f"line {line}" for line, res in on_mutants.items()
                 if code is True and res and res.get(s.name) is False]
        lines.append(f"| {s.name.removeprefix('suggested: ')} | {code_txt} | {', '.join(kills) or '-'} |")
    good = {n for n, ok in on_code.items() if ok}
    caught = [line for line, res in on_mutants.items() if res and any(res.get(n) is False for n in good)]
    lines += ["", f"Surviving mutants now caught: {len(caught)} of {len(on_mutants)}"
              + (f" (lines {', '.join(map(str, caught))})" if caught else "") + ".", ""]
    if gaps:
        lines += ["Coverage gaps the suggestions were written for:", *[f"- {g}" for g in gaps], ""]
    md = run_dir / "suggested-tests.md"
    md.write_text("\n".join(lines))
    return md


def docker_runner(run_dir: Path, sandbox: str = "docker") -> RunTests:
    from .exceptions import SandboxError
    from .orchestrator import make_sandbox
    from .testforge.runner import run_suite

    def run(app_dir: Path, scenarios: list) -> dict:
        box = make_sandbox(sandbox, app_dir)
        try:
            try:
                base = box.start()
            except SandboxError:
                return {}
            res = run_suite(name=f"suggested-{app_dir.name}", base_url=base, scenarios=scenarios,
                            out_dir=run_dir / "suggested-results", include_schema=False)
            return {t.id: t.outcome == "passed" for t in res.tests}
        finally:
            box.stop()
    return run
