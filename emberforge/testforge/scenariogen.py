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
MAX_OUTPUT_TOKENS = 24000  # batches of 12 ran past 16,000 on detailed APIs
BATCH_SIZE = 8  # criteria per call

TAGS = {"functional", "positive", "negative", "authentication", "authorization",
        "boundary", "validation", "error-handling", "business-logic"}

VISIBLE_FILE = "scenarios.visible.json"
HIDDEN_FILE = "scenarios.hidden.json"
VARIABLE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


# checks ------------------------------------------------------------------------------

def _is_date(v: str) -> bool:
    from datetime import date
    try:
        date.fromisoformat(v)
        return len(v) == 10
    except ValueError:
        return False


def _is_datetime(v: str) -> bool:
    """RFC 3339 date-time, as OpenAPI's format means: date, time and a timezone (Z or ±hh:mm)."""
    from datetime import datetime
    try:
        parsed = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return False
    return ("T" in v or "t" in v) and parsed.tzinfo is not None


def _is_uuid(v: str) -> bool:
    import uuid
    try:
        uuid.UUID(v)
        return True
    except ValueError:
        return False


# String formats the checker understands; any other format is treated as valid.
FORMATS = {
    "email": lambda v: __import__("re").fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v) is not None,
    "date": _is_date,
    "date-time": _is_datetime,
    "uuid": _is_uuid,
}


def _body_problem(spec: dict, schema, body, partial: bool = False) -> str | None:
    """Why `body` is invalid under the request schema, or None if it is valid.

    Covers what acceptance tests use: required fields, property counts, JSON types, string
    lengths and patterns, number ranges (inclusive and exclusive, OpenAPI 3.0 and 3.1 forms),
    multipleOf, enums and additionalProperties: false. Unknown constructs count as valid, so
    the check can only ever under-report, never reject a correct test.
    """
    import re
    from ..validation.contract_validator import _resolve, _types

    schema = _resolve(spec, schema)
    if not isinstance(schema, dict) or not isinstance(body, dict):
        return None
    props = {k: _resolve(spec, v) for k, v in (schema.get("properties") or {}).items()}
    if partial:  # an expected subset of a response: only the values given are checked
        return _values_problem(spec, props, body)
    for name in schema.get("required") or []:
        if name not in body:
            return f"required field {name!r} is missing"
    if schema.get("minProperties") is not None and len(body) < schema["minProperties"]:
        return f"the body has {len(body)} field(s), fewer than the minimum {schema['minProperties']}"
    if schema.get("maxProperties") is not None and len(body) > schema["maxProperties"]:
        return f"the body has {len(body)} field(s), more than the maximum {schema['maxProperties']}"
    if schema.get("additionalProperties") is False:
        extra = sorted(set(body) - set(props))
        if extra:
            return f"unknown field(s) {extra}"
    return _values_problem(spec, props, body)


def _values_problem(spec: dict, props: dict, body: dict, partial: bool = False) -> str | None:
    import re

    from ..validation.contract_validator import _resolve, _types
    json_type = {str: "string", bool: "boolean", int: "integer", float: "number",
                 list: "array", dict: "object", type(None): "null"}
    for name, value in body.items():
        rule = props.get(name)
        if not isinstance(rule, dict) or (isinstance(value, str) and VARIABLE.fullmatch(value)):
            continue  # "{saved}" is replaced at run time by the saved value, with its own type
        allowed = _types(spec, rule) | ({"null"} if _allows_null(spec, rule) else set())
        actual = json_type.get(type(value))
        if allowed and actual and actual not in allowed and not (actual == "integer" and "number" in allowed):
            return f"{name!r} is {actual}, the spec allows {'/'.join(sorted(allowed))}"
        if isinstance(value, str):
            lo, hi = rule.get("minLength"), rule.get("maxLength")
            if lo is not None and len(value) < lo:
                return f"{name!r} has length {len(value)}, below the minimum {lo}"
            if hi is not None and len(value) > hi:
                return f"{name!r} has length {len(value)}, above the maximum {hi}"
            fmt = rule.get("format")
            if fmt in FORMATS and not FORMATS[fmt](value):
                return f"{name!r} is not a valid {fmt}"
            if isinstance(rule.get("pattern"), str):
                try:
                    if not re.search(rule["pattern"], value):
                        return f"{name!r} does not match the pattern {rule['pattern']}"
                except re.error:
                    pass  # a pattern Python cannot read: treat as valid
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if rule.get("minimum") is not None and value < rule["minimum"]:
                return f"{name!r} is {value}, below the minimum {rule['minimum']}"
            if rule.get("maximum") is not None and value > rule["maximum"]:
                return f"{name!r} is {value}, above the maximum {rule['maximum']}"
            ex_lo, ex_hi = rule.get("exclusiveMinimum"), rule.get("exclusiveMaximum")
            if ex_lo is True:  # OpenAPI 3.0 form: exclusiveMinimum: true with minimum
                ex_lo = rule.get("minimum")
            if ex_hi is True:
                ex_hi = rule.get("maximum")
            if isinstance(ex_lo, (int, float)) and not isinstance(ex_lo, bool) and value <= ex_lo:
                return f"{name!r} is {value}, not above the exclusive minimum {ex_lo}"
            if isinstance(ex_hi, (int, float)) and not isinstance(ex_hi, bool) and value >= ex_hi:
                return f"{name!r} is {value}, not below the exclusive maximum {ex_hi}"
            step = rule.get("multipleOf")
            if isinstance(step, (int, float)) and not isinstance(step, bool) and step > 0:
                ratio = value / step
                if abs(ratio - round(ratio)) > 1e-9:
                    return f"{name!r} is {value}, not a multiple of {step}"
        if "enum" in rule and value not in rule["enum"]:
            return f"{name!r} is not one of {rule['enum']}"
        if isinstance(value, list):
            lo, hi = rule.get("minItems"), rule.get("maxItems")
            if lo is not None and len(value) < lo:
                return f"{name!r} has {len(value)} item(s), fewer than the minimum {lo}"
            if hi is not None and len(value) > hi:
                return f"{name!r} has {len(value)} item(s), more than the maximum {hi}"
            items = _resolve(spec, rule.get("items"))
            for n, item in enumerate(value):
                if isinstance(item, dict) and isinstance(items, dict):
                    inner = _body_problem(spec, items, item, partial)
                    if inner:
                        return f"{name!r}[{n}]: {inner}"
        if isinstance(value, dict) and (rule.get("properties") or rule.get("required")):
            inner = _body_problem(spec, rule, value, partial)
            if inner:
                return f"{name!r}: {inner}"
    return None


def _allows_null(spec: dict, rule: dict) -> bool:
    """type: [T, "null"], nullable: true (OpenAPI 3.0), or anyOf/oneOf with a null branch."""
    from ..validation.contract_validator import _resolve

    t = rule.get("type")
    if t == "null" or (isinstance(t, list) and "null" in t) or rule.get("nullable") is True:
        return True
    for key in ("anyOf", "oneOf"):
        for sub in rule.get(key) or []:
            sub = _resolve(spec, sub)
            if isinstance(sub, dict) and _allows_null(spec, sub):
                return True
    return False


def _without_placeholders(value):
    """Drop expected values that are "{saved variable}" placeholders: they are filled in at run time."""
    if isinstance(value, str) and VARIABLE.fullmatch(value):
        return None
    if isinstance(value, dict):
        return {k: v2 for k, v in value.items() if (v2 := _without_placeholders(v)) is not None
                or (v is None)}
    if isinstance(value, list):
        return [_without_placeholders(v) for v in value]
    return value


def _expectation_problem(spec: dict, op: dict, step) -> str | None:
    """Why the expected success-response values are impossible under the response schema."""
    from ..validation.contract_validator import _json_schema, _object

    statuses = step.expect.status if isinstance(step.expect.status, list) else [step.expect.status]
    codes = [str(c) for c in statuses if c is not None and 200 <= c < 300]
    if not codes or len(codes) != len([c for c in statuses if c is not None]):
        return None  # only check expectations that are purely about success responses
    schema = _json_schema(spec, (op.get("responses") or {}).get(codes[0]))
    if schema is None:
        return None
    props, _, is_array = _object(spec, schema)
    if step.expect.json_subset is not None and isinstance(step.expect.json_subset, dict) and not is_array:
        why = _values_problem(spec, props, _without_placeholders(step.expect.json_subset))
        if why:
            return why
    if step.expect.json_each_subset is not None and isinstance(step.expect.json_each_subset, dict) and is_array:
        return _values_problem(spec, props, _without_placeholders(step.expect.json_each_subset))
    return None


def _own_user(authorization: str) -> bool:
    """True for a per-scenario test user (test-token-<name>, not the shared alice or bob).

    A list a scenario's own user sees cannot be changed by other scenarios, so counting its
    items is safe; a shared user's list, or an unauthenticated one, can be.
    """
    from .fixtures import TEST_USERS, TOKEN_PREFIX
    token = authorization.removeprefix("Bearer ").strip()
    return token.startswith(TOKEN_PREFIX) and token not in TEST_USERS.values()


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


MALFORMED = re.compile(r"malformed|invalid json|not (valid )?json|unparse|syntax", re.IGNORECASE)


def _400_is_specified(bundle: SpecBundle, scenario) -> bool:
    """A 400 for a well-formed body is possible only when the requirements define one for a rule
    (an existing app refusing a whitespace-only field, say): a criterion the scenario names
    states it. A declared 400 response proves nothing (generated specs declare one for bad JSON),
    and a criterion about malformed JSON never counts, since scenario bodies are always valid JSON."""
    texts = [c.text for c in bundle.criteria if c.id in set(scenario.criteria)]
    return any(re.search(r"\b400\b", t) and not MALFORMED.search(t) for t in texts)


def check_scenarios(sfile: ScenarioFile, bundle: SpecBundle, *, required: set[str] | None = None,
                    taken_names: set[str] | None = None) -> list[str]:
    """Problems with a set of scenarios. `required`: criteria this set must cover (default all);
    `taken_names`: names already used by earlier batches."""
    problems: list[str] = []
    routes = _route_patterns(bundle.openapi)
    criteria = {c.id for c in bundle.criteria}
    must_cover = criteria if required is None else required
    taken = taken_names or set()
    covered: set[str] = set()
    names: set[str] = set()

    if not sfile.scenarios:
        return ["no scenarios were returned"]
    for s in sfile.scenarios:
        if s.name in names or s.name in taken:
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
            if match is not None and (step.expect.json_subset is not None or step.expect.json_each_subset is not None):
                why = _expectation_problem(bundle.openapi, bundle.openapi["paths"][match[1]][match[0].lower()], step)
                if why:
                    problems.append(f"{s.name!r} step {i}: expects a response the spec does not allow: {why}. "
                                    "Use a saved variable such as \"{id}\" for values the server assigns")
            if match is not None and (step.expect.json_each_subset is not None or step.expect.json_length is not None):
                from ..validation.contract_validator import _json_schema, _object
                op = bundle.openapi["paths"][match[1]][match[0].lower()]
                codes = sorted(str(c) for c in (op.get("responses") or {}) if str(c).startswith("2"))
                body_schema = _json_schema(bundle.openapi, (op.get("responses") or {}).get(codes[0])) if codes else None
                is_list = body_schema is not None and _object(bundle.openapi, body_schema)[2]
                if body_schema is not None and not is_list:
                    problems.append(f"{s.name!r} step {i}: checks the response as a list, but the spec says "
                                    f"{match[0]} {match[1]} returns an object; check its fields with json_subset")
                elif (step.expect.json_length is not None and "?" not in step.path
                      and not _own_user(step.headers.get("Authorization", ""))):
                    problems.append(f"{s.name!r} step {i}: counts the items of an unfiltered list, which depends "
                                    "on what other scenarios created; filter by a value only this scenario uses "
                                    "(for example a unique category) or use json_each_subset")
            if match is not None and step.sends_body and isinstance(step.body, dict) and step.expect.status is not None:
                op = bundle.openapi["paths"][match[1]][match[0].lower()]
                req = (((op.get("requestBody") or {}).get("content") or {}).get("application/json") or {}).get("schema")
                if req is not None and not _literal_path_invalid(bundle.openapi, op, match[1], path):
                    why = _body_problem(bundle.openapi, req, step.body)
                    wanted = step.expect.status if isinstance(step.expect.status, list) else [step.expect.status]
                    # Only this direction is sound. A body valid under the schema may still be
                    # rejected by a business rule the schema cannot express (check-out before
                    # check-in, overlapping bookings), so "valid body, expects 422" is not flagged.
                    if why is not None and all(200 <= c < 300 for c in wanted):
                        problems.append(f"{s.name!r} step {i}: expects success, but the body is invalid "
                                        f"under the spec: {why}")
            used = set(VARIABLE.findall(step.path))
            for value in step.headers.values():
                used |= set(VARIABLE.findall(value))
            for var in sorted(used - saved):
                # A literal like {todo_id} copied from the spec is a mistake: it must be saved first.
                problems.append(f"{s.name!r} step {i}: uses {{{var}}} before any step saves it")
            statuses = step.expect.status if isinstance(step.expect.status, list) else [step.expect.status]
            if step.sends_body and 400 in statuses and not _400_is_specified(bundle, s):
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

    for c in sorted(must_cover - covered, key=lambda x: int(x.split("-")[1])):
        problems.append(f"{c}: no scenario checks this criterion")
    return problems


MAX_REPEAT = 100_000


def expand_repeats(value):
    """Replace {"$repeat": "a", "times": 101} with "aaa...a" (exactly 101), anywhere in a value.

    Long boundary strings written out by the model were miscounted and, for big limits, ran
    away into answers of 100,000+ characters. The shorthand keeps answers small and exact.
    """
    if isinstance(value, dict):
        if set(value) == {"$repeat", "times"} and isinstance(value["$repeat"], str) \
                and isinstance(value["times"], int) and not isinstance(value["times"], bool) \
                and 0 <= value["times"] * max(len(value["$repeat"]), 1) <= MAX_REPEAT:
            return value["$repeat"] * value["times"]
        return {k: expand_repeats(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_repeats(v) for v in value]
    return value


MISSING_UUID = "00000000-0000-4000-8000-000000000000"


def _missing_value(spec: dict, schema) -> str | None:
    """A path value that is valid for the parameter's schema but names nothing that exists, or
    None when no such value can be made safely (a pattern, an enum, a tight range)."""
    from ..validation.contract_validator import _resolve, _types
    schema = _resolve(spec, schema) if schema is not None else {}
    if not isinstance(schema, dict) or schema.get("enum") or schema.get("pattern"):
        return None
    types = _types(spec, schema) or {"string"}
    if types & {"integer", "number"}:
        top = schema.get("maximum")
        return "999999999" if top is None or top >= 999999999 else None
    if "string" not in types:
        return None
    if schema.get("format") == "uuid":
        return MISSING_UUID
    if schema.get("format"):
        return None
    value = "missing-0"
    lo, hi = schema.get("minLength") or 0, schema.get("maxLength")
    value = value + "0" * max(0, lo - len(value))
    return value if hi is None or len(value) <= hi else None


def fill_unknown_ids(sfile: ScenarioFile, spec: dict) -> int:
    """Found in real runs: a "not found" test written as GET /books/{book_id}, copying the
    contract's path template, where nothing ever saved book_id. The intent is plain (an id that
    does not exist), so the placeholder is replaced by such an id, valid for the parameter's
    schema. Only steps that expect 404 and nothing else are changed; anything else stays a problem
    for the model to fix. Returns how many placeholders were filled."""
    routes = _route_patterns(spec)
    filled = 0
    for s in sfile.scenarios:
        saved: set[str] = set()
        for step in s.steps:
            statuses = step.expect.status if isinstance(step.expect.status, list) else [step.expect.status]
            path, _, query = step.path.partition("?")
            unknown = set(VARIABLE.findall(path)) - saved
            if unknown and statuses == [404]:
                match = next(((m, sp) for m, rx, sp in routes if m == step.method and rx.match(path)), None)
                if match is not None:
                    op = spec["paths"][match[1]][match[0].lower()]
                    params = {q.get("name"): q.get("schema") for q in
                              [*(spec["paths"][match[1]].get("parameters") or []), *(op.get("parameters") or [])]
                              if isinstance(q, dict) and q.get("in") == "path"}
                    segments = path.split("/")
                    for k, (mine, theirs) in enumerate(zip(segments, match[1].split("/"))):
                        var, param = VARIABLE.fullmatch(mine), VARIABLE.fullmatch(theirs)
                        if var and param and var[1] in unknown:
                            value = _missing_value(spec, params.get(param[1]))
                            if value is not None:
                                segments[k] = value
                                filled += 1
                    step.path = "/".join(segments) + (f"?{query}" if query else "")
            saved |= set(step.save)
    return filled


def _parse(bundle: SpecBundle, required: set[str] | None = None, taken: set[str] | None = None):
    def parse(answer: object) -> tuple[ScenarioFile | None, list[str]]:
        answer = expand_repeats(answer)
        try:
            sfile = ScenarioFile.model_validate({"scenarios": (answer or {}).get("scenarios")}
                                                if isinstance(answer, dict) else answer)
        except ValidationError as exc:
            return None, ["the answer does not match the required JSON shape",
                          *(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:10])]
        fill_unknown_ids(sfile, bundle.openapi)
        return sfile, check_scenarios(sfile, bundle, required=required, taken_names=taken)
    return parse


def _needs_auth(spec: dict) -> bool:
    return bool(spec.get("security")) or any(op.get("security") for _, _, op in operations(spec))


def generate_scenarios(gateway: Gateway, *, run_id: str, bundle: SpecBundle,
                       max_attempts: int = 2, extra: str = "", auth: AuthHeader | None = None) -> ScenarioFile:
    """Return checked scenarios for the contract, or raise ContractViolation.

    Criteria are handled in batches of BATCH_SIZE, one call each, so every answer stays well
    inside the output limit however large the API is. Each batch is checked (and retried) on
    its own, must cover its own criteria, and may not reuse an earlier batch's names. The spec
    and the full criteria list come first in every prompt, so the shared prefix is cached.
    """
    import json
    system = (PROMPTS / "scenarios.md").read_text()
    contract = ("OpenAPI spec:\n" + json.dumps(bundle.openapi, indent=1) + "\n\nAll acceptance criteria:\n"
                + "\n".join(f"- {c.id}: {c.text} (endpoints: {', '.join(c.endpoints)})" for c in bundle.criteria))
    batches = [bundle.criteria[i:i + BATCH_SIZE] for i in range(0, len(bundle.criteria), BATCH_SIZE)]
    scenarios: list[Scenario] = []
    for n, batch in enumerate(batches, 1):
        ids = [c.id for c in batch]
        taken = {s.name for s in scenarios}
        user = (contract + (f"\n\n{extra}" if extra else "")
                + f"\n\nWrite the scenarios for these criteria only: {', '.join(ids)}."
                + (f"\nThese scenario names are already used; do not reuse them: {', '.join(sorted(taken))}"
                   if taken else ""))
        part = gateway.ask_checked(run_id=run_id, stage=f"scenarios.{n}" if len(batches) > 1 else "scenarios",
                                   label=f"Scenario generator (batch {n} of {len(batches)})"
                                   if len(batches) > 1 else "Scenario generator",
                                   system=system, user=user, parse=_parse(bundle, set(ids), taken),
                                   max_attempts=max_attempts, max_tokens=MAX_OUTPUT_TOKENS)
        scenarios += part.scenarios
    sfile = ScenarioFile(scenarios=scenarios)
    # Spec tests on protected endpoints run as alice (or the caller's choice). Never the model's.
    if auth is None and _needs_auth(bundle.openapi):
        auth = AuthHeader(header="Authorization", value=bearer("alice"))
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
