"""Test quality: what the scenarios actually exercise, per endpoint, against the spec.

Counted from the locked scenarios (visible and hidden) and the spec, not judged by a model.
A kind of test is only expected where the spec makes it applicable:

  success        always
  missing_auth   (401) when the operation requires authentication
  other_user     (403) when the operation declares a 403 response
  not_found      (404) when the path has a parameter
  invalid_input  (422) when the operation takes a body or parameters
  boundary       when the request declares length or range limits
"""
from __future__ import annotations

from ..schemas import EndpointCoverage, Scenario, TestQuality
from ..testforge.scenariogen import _route_patterns
from ..validation.contract_validator import _resolve, _uses_security, operations

LABELS = {"success": "a success case", "missing_auth": "a missing or invalid login (401)",
          "other_user": "another user's data (403)", "not_found": "an unknown id (404)",
          "invalid_input": "invalid input (422)", "boundary": "a boundary value"}


def _has_limits(spec: dict, op: dict) -> bool:
    keys = {"minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}
    schemas = [p.get("schema") for p in op.get("parameters", []) if isinstance(p, dict)]
    body = (((op.get("requestBody") or {}).get("content") or {}).get("application/json") or {}).get("schema")
    body = _resolve(spec, body)
    if isinstance(body, dict):
        schemas += list((body.get("properties") or {}).values())
    return any(isinstance(s := _resolve(spec, x), dict) and keys & set(s) for x in schemas)


def measure(spec: dict, criteria: list[str], visible: list[Scenario], hidden: list[Scenario]) -> TestQuality:
    routes = _route_patterns(spec)
    ops = {(m, p): op for m, p, op in operations(spec)}
    expected: dict[tuple[str, str], set[int]] = {k: set() for k in ops}
    count: dict[tuple[str, str], set[str]] = {k: set() for k in ops}
    boundary: dict[tuple[str, str], bool] = {k: False for k in ops}

    everything = visible + hidden
    for s in everything:
        for step in s.steps:
            path = step.path.split("?", 1)[0]
            key = next(((m, p) for m, rx, p in routes if m == step.method and rx.match(path)), None)
            if key is None:
                continue
            count[key].add(s.name)
            codes = step.expect.status if isinstance(step.expect.status, list) else [step.expect.status]
            expected[key] |= {c for c in codes if c is not None}
            if "boundary" in s.tags:
                boundary[key] = True

    global_security = spec.get("security") or []
    per_endpoint, gaps = [], []
    for (method, path), op in ops.items():
        codes = {str(c) for c in (op.get("responses") or {})}
        seen = expected[(method, path)]
        takes_input = "requestBody" in op or bool(op.get("parameters"))
        cov = EndpointCoverage(
            endpoint=f"{method} {path}",
            scenarios=len(count[(method, path)]),
            success=any(200 <= c < 300 for c in seen),
            missing_auth=(401 in seen) if _uses_security(op, global_security) else None,
            other_user=(403 in seen) if "403" in codes else None,
            not_found=(404 in seen) if "{" in path else None,
            invalid_input=(422 in seen) if takes_input else None,
            boundary=boundary[(method, path)] if _has_limits(spec, op) else None,
        )
        per_endpoint.append(cov)
        missing = [LABELS[k] for k in LABELS if getattr(cov, k) is False]
        if cov.scenarios == 0:
            gaps.append(f"{cov.endpoint}: no scenario exercises it (only the spec tests do)")
        elif missing:
            gaps.append(f"{cov.endpoint}: no scenario tests {', '.join(missing)}")

    covered = {c for s in everything for c in s.criteria}
    return TestQuality(
        endpoints=len(ops), endpoints_covered=sum(c.scenarios > 0 for c in per_endpoint),
        criteria=len(criteria), criteria_covered=len(covered & set(criteria)),
        scenarios=len(everything), hidden_scenarios=len(hidden),
        per_endpoint=per_endpoint, gaps=gaps)
