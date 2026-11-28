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

HIDDEN_PERCENT = 30


def load(path: Path) -> dict:
    data = json.loads(Path(path).read_text())
    for sc in data.get("scenarios", []):
        if not sc.get("name") or not sc.get("steps"):
            raise ValueError(f"Scenario needs a name and steps: {sc!r}")
    return data


def is_hidden(scenario: dict) -> bool:
    """Stable split: the same scenario always lands in the same set.

    An explicit "hidden": true/false in the scenario overrides the hash.
    """
    if "hidden" in scenario:
        return bool(scenario["hidden"])
    digest = hashlib.sha256(scenario["name"].encode()).digest()
    return digest[0] % 100 < HIDDEN_PERCENT


def split(scenarios: list[dict]) -> tuple[list[dict], list[dict]]:
    visible = [s for s in scenarios if not is_hidden(s)]
    hidden = [s for s in scenarios if is_hidden(s)]
    return visible, hidden


def _fill(value: Any, saved: dict) -> Any:
    if isinstance(value, str):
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


def run_scenario(client: httpx.Client, scenario: dict) -> None:
    """Run every step; raise AssertionError with a readable message on the first failure."""
    saved: dict = {}
    for i, step in enumerate(scenario["steps"], 1):
        method = step["method"].upper()
        path = _fill(step["path"], saved)
        resp = client.request(
            method, path,
            headers=_fill(step.get("headers", {}), saved),
            json=_fill(step["json"], saved) if "json" in step else None,
        )
        expect = step.get("expect", {})
        label = f"step {i} ({method} {path})"
        body_text = resp.text[:500]
        if "status" in expect:
            allowed = expect["status"] if isinstance(expect["status"], list) else [expect["status"]]
            assert resp.status_code in allowed, (
                f"{label}: expected status {expect['status']}, got {resp.status_code}. Body: {body_text}"
            )
        if "json_subset" in expect:
            problem = _subset_mismatch(_fill(expect["json_subset"], saved), resp.json())
            assert problem is None, f"{label}: {problem}. Body: {body_text}"
        if "json_each_subset" in expect:
            items = resp.json()
            assert isinstance(items, list), f"{label}: expected a list. Body: {body_text}"
            for n, item in enumerate(items):
                problem = _subset_mismatch(_fill(expect["json_each_subset"], saved), item, f"$[{n}]")
                assert problem is None, f"{label}: {problem}. Body: {body_text}"
        if "json_length" in expect:
            n = len(resp.json())
            assert n == expect["json_length"], f"{label}: expected {expect['json_length']} items, got {n}"
        for name, field in step.get("save", {}).items():
            saved[name] = resp.json()[field]
