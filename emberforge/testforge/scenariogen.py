"""Scenario generator: writes the acceptance tests from the contract, before any code exists.

1. One model call (plus one retry) turns the spec and acceptance criteria into scenarios.
   It never sees code, so the tests cannot simply mirror an implementation's bugs.
2. The scenarios are checked without the model: every criterion covered, every step on a
   real endpoint, variables saved before use, tags from a fixed list, names unique.
3. They are split into a visible and a hidden set, so that each test category with two or
   more scenarios has at least one in each set.
4. Both sets are written to the run folder, made read-only, and fingerprinted in the run
   store. verify_locks() must pass before hidden validation runs.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path

from pydantic import ValidationError

from ..exceptions import ScenariosTampered
from ..gateway import Gateway
from ..schemas import AuthHeader, Scenario, ScenarioFile, SpecBundle
from ..store import Store
from ..validation.contract_validator import operations
from .fixtures import bearer

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
MAX_OUTPUT_TOKENS = 12000

TAGS = {"functional", "positive", "negative", "authentication", "authorization",
        "boundary", "validation", "error-handling", "business-logic"}
# Categories that must appear in both the visible and the hidden set when possible.
BALANCED_TAGS = ("authentication", "authorization", "boundary", "validation",
                 "error-handling", "business-logic")

VISIBLE_FILE = "scenarios.visible.json"
HIDDEN_FILE = "scenarios.hidden.json"
VARIABLE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


# checks ------------------------------------------------------------------------------

def _route_patterns(spec: dict) -> list[tuple[str, re.Pattern, str]]:
    return [(method, re.compile("^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(path)) + "$"), path)
            for method, path, _ in operations(spec)]


def check_scenarios(sfile: ScenarioFile, bundle: SpecBundle) -> list[str]:
    problems: list[str] = []
    routes = _route_patterns(bundle.openapi)
    criteria = {c.id for c in bundle.criteria}
    covered: set[str] = set()
    names: set[str] = set()

    if not sfile.scenarios:
        return ["no scenarios were returned"]
    for s in sfile.scenarios:
        if s.name in names:
            problems.append(f"{s.name!r}: duplicate scenario name")
        names.add(s.name)
        if not s.criteria:
            problems.append(f"{s.name!r}: names no acceptance criteria")
        for c in s.criteria:
            if c not in criteria:
                problems.append(f"{s.name!r}: refers to unknown criterion {c}")
            covered.add(c)
        bad_tags = set(s.tags) - TAGS
        if bad_tags:
            problems.append(f"{s.name!r}: unknown tags {sorted(bad_tags)}")
        if not s.tags:
            problems.append(f"{s.name!r}: has no tags")

        saved: set[str] = set()
        for i, step in enumerate(s.steps, 1):
            path = step.path.split("?", 1)[0]
            if not any(m == step.method and rx.match(path) for m, rx, _ in routes):
                problems.append(f"{s.name!r} step {i}: {step.method} {step.path} is not in the spec")
            used = set(VARIABLE.findall(step.path))
            for value in step.headers.values():
                used |= set(VARIABLE.findall(value))
            for var in sorted(used - saved):
                # A literal like {todo_id} copied from the spec is a mistake: it must be saved first.
                problems.append(f"{s.name!r} step {i}: uses {{{var}}} before any step saves it")
            saved |= set(step.save)

    for c in sorted(criteria - covered, key=lambda x: int(x.split("-")[1])):
        problems.append(f"{c}: no scenario checks this criterion")
    return problems


def _parse(bundle: SpecBundle):
    def parse(answer: object) -> tuple[ScenarioFile | None, list[str]]:
        try:
            sfile = ScenarioFile.model_validate({"scenarios": (answer or {}).get("scenarios")}
                                                if isinstance(answer, dict) else answer)
        except ValidationError as exc:
            return None, ["the answer does not match the required JSON shape",
                          *(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:10])]
        return sfile, check_scenarios(sfile, bundle)
    return parse


def _needs_auth(spec: dict) -> bool:
    return bool(spec.get("security")) or any(op.get("security") for _, _, op in operations(spec))


def generate_scenarios(gateway: Gateway, *, run_id: str, bundle: SpecBundle,
                       max_attempts: int = 2) -> ScenarioFile:
    """Return checked scenarios for the contract, or raise ContractViolation."""
    import json
    user = ("OpenAPI spec:\n" + json.dumps(bundle.openapi, indent=1) +
            "\n\nAcceptance criteria:\n" +
            "\n".join(f"- {c.id}: {c.text} (endpoints: {', '.join(c.endpoints)})" for c in bundle.criteria))
    sfile = gateway.ask_checked(run_id=run_id, stage="scenarios", label="Scenario generator",
                                system=(PROMPTS / "scenarios.md").read_text(), user=user,
                                parse=_parse(bundle), max_attempts=max_attempts,
                                max_tokens=MAX_OUTPUT_TOKENS)
    # Spec tests on protected endpoints run as alice. Set by us, never by the model.
    auth = AuthHeader(header="Authorization", value=bearer("alice")) if _needs_auth(bundle.openapi) else None
    return ScenarioFile(auth=auth, scenarios=sfile.scenarios)


# visible / hidden split --------------------------------------------------------------

def _digest(name: str) -> bytes:
    return hashlib.sha256(name.encode()).digest()


def balanced_split(scenarios: list[Scenario]) -> list[Scenario]:
    """Return the scenarios with `hidden` set on every one.

    Starts from the stable hash split (explicit choices are kept), then moves scenarios
    so each balanced category with 2+ scenarios appears in both sets. Deterministic.
    """
    from .scenarios import is_hidden

    explicit = {s.name for s in scenarios if s.hidden is not None}
    hidden = {s.name: is_hidden(s) for s in scenarios}

    for _ in range(3):  # a move for one tag can upset another; settle in a few passes
        changed = False
        for tag in BALANCED_TAGS:
            group = sorted((s for s in scenarios if tag in s.tags), key=lambda s: _digest(s.name))
            movable = [s for s in group if s.name not in explicit]
            if len(group) < 2 or not movable:
                continue
            if not any(hidden[s.name] for s in group):
                hidden[movable[0].name], changed = True, True
            elif all(hidden[s.name] for s in group):
                hidden[movable[-1].name], changed = False, True
        if not changed:
            break

    if len(scenarios) >= 2:  # never leave either set empty
        ordered = sorted((s for s in scenarios if s.name not in explicit), key=lambda s: _digest(s.name))
        if ordered and not any(hidden.values()):
            hidden[ordered[0].name] = True
        if ordered and all(hidden.values()):
            hidden[ordered[-1].name] = False
    return [s.model_copy(update={"hidden": hidden[s.name]}) for s in scenarios]


# locking -----------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def lock_scenarios(store: Store, run_id: str, run_dir: Path, sfile: ScenarioFile) -> tuple[Path, Path]:
    """Split, write both sets read-only, and record their fingerprints. Returns the two paths."""
    split = balanced_split(sfile.scenarios)
    paths = []
    for name, want_hidden in ((VISIBLE_FILE, False), (HIDDEN_FILE, True)):
        part = ScenarioFile(auth=sfile.auth, scenarios=[s for s in split if s.hidden is want_hidden])
        path = Path(run_dir) / name
        path.write_text(part.model_dump_json(by_alias=True, exclude_unset=True, indent=2))
        os.chmod(path, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)  # read-only
        store.save_lock(run_id, name, _sha256(path))
        paths.append(path)
    return paths[0], paths[1]


def verify_locks(store: Store, run_id: str, run_dir: Path) -> None:
    """Raise ScenariosTampered unless both locked files are present and unchanged."""
    locks = store.get_locks(run_id)
    for name in (VISIBLE_FILE, HIDDEN_FILE):
        path = Path(run_dir) / name
        if name not in locks:
            raise ScenariosTampered(f"{name} was never locked for run {run_id}")
        if not path.exists():
            raise ScenariosTampered(f"{name} is missing from {run_dir}")
        if _sha256(path) != locks[name]:
            raise ScenariosTampered(f"{name} changed after it was locked")


def load_locked(store: Store, run_id: str, run_dir: Path) -> tuple[ScenarioFile, ScenarioFile]:
    """Verify the locks, then return (visible, hidden)."""
    verify_locks(store, run_id, run_dir)
    return tuple(ScenarioFile.model_validate_json((Path(run_dir) / n).read_text())
                 for n in (VISIBLE_FILE, HIDDEN_FILE))
