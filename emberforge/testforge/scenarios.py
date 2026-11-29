"""Scenario tests: multi-step HTTP checks for business logic, auth and permissions.

A scenario file is JSON:

    {"auth": {"header": "Authorization", "value": "Bearer ..."},   # optional, used by spec tests
     "scenarios": [
        {"name": "owner can delete own todo",
         "tags": ["authorization"],
         "steps": [
            {"method": "POST", "path": "/todos", "headers": {...}, "json": {...},
             "expect": {"status": 201, "json_subset": {"done": false}},
             "save": {"todo_id": "id"}},
            {"method": "DELETE", "path": "/todos/{todo_id}", "expect": {"status": 204}}
         ]}
     ]}

Values written as "{name}" in paths, headers and bodies are filled from earlier `save`s.

`expect` supports: status (int or list), json_subset, json_each_subset (every list item
must match), json_length. All scenarios share one server, so avoid assertions that
depend on what other scenarios created (prefer json_each_subset to json_length).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx

from ..schemas import Scenario, ScenarioFile

HIDDEN_PERCENT = 30


def load(path: Path) -> ScenarioFile:
    return ScenarioFile.model_validate_json(Path(path).read_text())


def dump(scenarios: list[Scenario]) -> str:
    """Serialise for the pytest worker; unset fields stay unset (a step without "json" sends no body)."""
    return json.dumps([s.model_dump(mode="json", by_alias=True, exclude_unset=True) for s in scenarios],
                      indent=2)


# Categories that should appear in both the visible and the hidden set when possible.
BALANCED_TAGS = ("authentication", "authorization", "boundary", "validation",
                 "error-handling", "business-logic")


def _digest(name: str) -> bytes:
    return hashlib.sha256(name.encode()).digest()


def is_hidden(scenario: Scenario) -> bool:
    """A single scenario's hash vote (used when no split context is available).

    An explicit "hidden": true/false in the scenario overrides the hash.
    """
    if scenario.hidden is not None:
        return scenario.hidden
    return int.from_bytes(_digest(scenario.name)[:8], "big") % 100 < HIDDEN_PERCENT


def assign_hidden(scenarios: list[Scenario]) -> dict[str, bool]:
    """Decide which scenarios are hidden. Deterministic for a given set of scenarios.

    1. Explicit "hidden" values are kept.
    2. The others are taken in a fixed order (hash of the name) and hidden until
       HIDDEN_PERCENT of all scenarios are hidden...
    3. ...but never one whose hiding would leave any of its acceptance criteria with no
       visible scenario: RepairForge must be able to see every behaviour it is judged on.
       Hidden tests are held-out variants, not unseen requirements.
    4. Each balanced category with 2+ scenarios gets at least one hidden and one visible
       scenario where rule 3 allows.
    """
    explicit = {s.name: s.hidden for s in scenarios if s.hidden is not None}
    hidden = {s.name: bool(explicit.get(s.name, False)) for s in scenarios}
    order = sorted((s for s in scenarios if s.name not in explicit), key=lambda s: _digest(s.name))

    def visible_for(criterion: str) -> int:
        return sum(1 for s in scenarios if criterion in s.criteria and not hidden[s.name])

    def can_hide(s: Scenario) -> bool:
        return not hidden[s.name] and all(visible_for(c) >= 2 for c in s.criteria)

    target = round(len(scenarios) * HIDDEN_PERCENT / 100)
    if len(scenarios) >= 2:
        target = max(target, 1)
    for s in order:
        if sum(hidden.values()) >= target:
            break
        if can_hide(s):
            hidden[s.name] = True

    for tag in BALANCED_TAGS:
        group = [s for s in scenarios if tag in s.tags]
        movable = [s for s in order if tag in s.tags]
        if len(group) < 2:
            continue
        if not any(hidden[s.name] for s in group):
            for s in movable:
                if can_hide(s):
                    hidden[s.name] = True
                    break
        elif all(hidden[s.name] for s in group) and movable:
            hidden[movable[-1].name] = False
    return hidden


def split(scenarios: list[Scenario]) -> tuple[list[Scenario], list[Scenario]]:
    hidden = assign_hidden(scenarios)
    return ([s for s in scenarios if not hidden[s.name]],
            [s for s in scenarios if hidden[s.name]])


def _fill(value: Any, saved: dict) -> Any:
    """Replace {name} with saved values. A value that is exactly "{name}" takes the saved
    value with its own type (12 stays the integer 12); inside a longer string it is text."""
    if isinstance(value, str):
        if value.startswith("{") and value.endswith("}") and value[1:-1] in saved:
            return saved[value[1:-1]]
        for key, val in saved.items():
            value = value.replace("{" + key + "}", str(val))
        return value
    if isinstance(value, dict):
        return {k: _fill(v, saved) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, saved) for v in value]
    return value


def _subset_mismatch(expected: Any, actual: Any, where: str = "$") -> str | None:
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return f"{where}: expected an object, got {type(actual).__name__}"
        for k, v in expected.items():
            if k not in actual:
                return f"{where}.{k}: missing"
            problem = _subset_mismatch(v, actual[k], f"{where}.{k}")
            if problem:
                return problem
        return None
    if expected != actual:
        return f"{where}: expected {expected!r}, got {actual!r}"
    return None


def run_scenario(client: httpx.Client, scenario: Scenario) -> None:
    """Run every step; raise AssertionError with a readable message on the first failure."""
    saved: dict = {}
    for i, step in enumerate(scenario.steps, 1):
        path = _fill(step.path, saved)
        kwargs: dict = {"headers": _fill(step.headers, saved)}
        if step.sends_body:
            kwargs["json"] = _fill(step.body, saved)
        resp = client.request(step.method, path, **kwargs)
        expect = step.expect
        label = f"step {i} ({step.method} {path})"
        body_text = resp.text[:500]
        if expect.status is not None:
            allowed = expect.status if isinstance(expect.status, list) else [expect.status]
            assert resp.status_code in allowed, (
                f"{label}: expected status {expect.status}, got {resp.status_code}. Body: {body_text}"
            )
        if expect.json_subset is not None:
            problem = _subset_mismatch(_fill(expect.json_subset, saved), resp.json())
            assert problem is None, f"{label}: {problem}. Body: {body_text}"
        if expect.json_each_subset is not None:
            items = resp.json()
            assert isinstance(items, list), f"{label}: expected a list. Body: {body_text}"
            for n, item in enumerate(items):
                problem = _subset_mismatch(_fill(expect.json_each_subset, saved), item, f"$[{n}]")
                assert problem is None, f"{label}: {problem}. Body: {body_text}"
        if expect.json_length is not None:
            n = len(resp.json())
            assert n == expect.json_length, f"{label}: expected {expect.json_length} items, got {n}"
        for name, field in step.save.items():
            data = resp.json()
            assert isinstance(data, dict) and field in data, f"{label}: cannot save {field!r} from response"
            saved[name] = data[field]
