"""Scenario generator: writes the acceptance tests from the contract, before any code exists.

1. One model call (plus one retry) turns the spec and acceptance criteria into scenarios.
   It never sees code, so the tests cannot simply mirror an implementation's bugs.
2. The scenarios are checked without the model: every criterion covered, every step on a
   real endpoint, variables saved before use, tags from a fixed list, names unique.
3. They are split into a visible and a hidden set (about 30% hidden) so that every
   acceptance criterion keeps a visible scenario and each test category appears in both.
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
from .scenarios import BALANCED_TAGS, assign_hidden  # noqa: F401 (BALANCED_TAGS re-exported)

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
MAX_OUTPUT_TOKENS = 12000

TAGS = {"functional", "positive", "negative", "authentication", "authorization",
        "boundary", "validation", "error-handling", "business-logic"}

VISIBLE_FILE = "scenarios.visible.json"
HIDDEN_FILE = "scenarios.hidden.json"
VARIABLE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


# checks ------------------------------------------------------------------------------

def _body_problem(spec: dict, schema, body) -> str | None:
    """Why `body` is invalid under the request schema, or None if it is valid.

    Covers what acceptance tests use: required fields, JSON types, string lengths, number
    ranges, enums and additionalProperties: false. Unknown constructs count as valid.
    """
    from ..validation.contract_validator import _resolve, _types

    schema = _resolve(spec, schema)
    if not isinstance(schema, dict) or not isinstance(body, dict):
        return None
    props = {k: _resolve(spec, v) for k, v in (schema.get("properties") or {}).items()}
    for name in schema.get("required") or []:
        if name not in body:
            return f"required field {name!r} is missing"
    if schema.get("additionalProperties") is False:
        extra = sorted(set(body) - set(props))
        if extra:
            return f"unknown field(s) {extra}"
    json_type = {str: "string", bool: "boolean", int: "integer", float: "number",
                 list: "array", dict: "object", type(None): "null"}
    for name, value in body.items():
        rule = props.get(name)
        if not isinstance(rule, dict):
            continue
        allowed = _types(spec, rule) | ({"null"} if "null" in str(rule.get("anyOf", "")) else set())
        actual = json_type.get(type(value))
        if allowed and actual and actual not in allowed and not (actual == "integer" and "number" in allowed):
            return f"{name!r} is {actual}, the spec allows {'/'.join(sorted(allowed))}"
        if isinstance(value, str):
            lo, hi = rule.get("minLength"), rule.get("maxLength")
            if lo is not None and len(value) < lo:
                return f"{name!r} has length {len(value)}, below the minimum {lo}"
            if hi is not None and len(value) > hi:
                return f"{name!r} has length {len(value)}, above the maximum {hi}"
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if rule.get("minimum") is not None and value < rule["minimum"]:
                return f"{name!r} is {value}, below the minimum {rule['minimum']}"
            if rule.get("maximum") is not None and value > rule["maximum"]:
                return f"{name!r} is {value}, above the maximum {rule['maximum']}"
        if "enum" in rule and value not in rule["enum"]:
            return f"{name!r} is not one of {rule['enum']}"
    return None


def _literal_path_invalid(spec: dict, op: dict, template: str, path: str) -> bool:
    """True if a literal path segment breaks its parameter's schema (e.g. /todos/0 with minimum 1)."""
    from ..validation.contract_validator import _resolve

    params = {p.get("name"): _resolve(spec, p.get("schema")) for p in op.get("parameters", [])
              if isinstance(p, dict) and p.get("in") == "path"}
    for t_part, part in zip(template.strip("/").split("/"), path.strip("/").split("/")):
        if t_part.startswith("{") and not part.startswith("{"):
            rule = params.get(t_part[1:-1]) or {}
            if rule.get("type") == "integer":
                if not part.lstrip("-").isdigit():
                    return True
                n = int(part)
                if (rule.get("minimum") is not None and n < rule["minimum"]) or \
                        (rule.get("maximum") is not None and n > rule["maximum"]):
                    return True
    return False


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
            match = next(((m, p) for m, rx, p in routes if m == step.method and rx.match(path)), None)
            if match is None:
                problems.append(f"{s.name!r} step {i}: {step.method} {step.path} is not in the spec")
            elif step.sends_body and isinstance(step.body, dict) and step.expect.status is not None:
                op = bundle.openapi["paths"][match[1]][match[0].lower()]
                req = (((op.get("requestBody") or {}).get("content") or {}).get("application/json") or {}).get("schema")
                if req is not None and not _literal_path_invalid(bundle.openapi, op, match[1], path):
                    why = _body_problem(bundle.openapi, req, step.body)
                    wanted = step.expect.status if isinstance(step.expect.status, list) else [step.expect.status]
                    if why is None and all(c == 422 for c in wanted):
                        problems.append(f"{s.name!r} step {i}: expects 422, but every value it sends is "
                                        "valid under the spec (check string lengths and limits)")
                    elif why is not None and all(200 <= c < 300 for c in wanted):
                        problems.append(f"{s.name!r} step {i}: expects success, but the body is invalid "
                                        f"under the spec: {why}")
            used = set(VARIABLE.findall(step.path))
            for value in step.headers.values():
                used |= set(VARIABLE.findall(value))
            for var in sorted(used - saved):
                # A literal like {todo_id} copied from the spec is a mistake: it must be saved first.
                problems.append(f"{s.name!r} step {i}: uses {{{var}}} before any step saves it")
            statuses = step.expect.status if isinstance(step.expect.status, list) else [step.expect.status]
            if step.sends_body and 400 in statuses:
                problems.append(
                    f"{s.name!r} step {i}: expects 400, but scenario bodies are always sent as valid "
                    "JSON, so they cannot produce a malformed-JSON 400; the spec tests cover that. "
                    "Test invalid values (expect 422) instead")
            if isinstance(step.body, dict) and isinstance(step.expect.json_subset, dict):
                for key, sent in step.body.items():
                    want = step.expect.json_subset.get(key)
                    if (isinstance(sent, str) and isinstance(want, str) and sent != want
                            and set(sent) == set(want)):
                        problems.append(
                            f"{s.name!r} step {i}: sends {key!r} of length {len(sent)} but expects "
                            f"it back with length {len(want)}; the expected value must equal the "
                            "value sent")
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

def balanced_split(scenarios: list[Scenario]) -> list[Scenario]:
    """Return the scenarios with `hidden` set on every one (rules in scenarios.assign_hidden)."""
    hidden = assign_hidden(scenarios)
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
