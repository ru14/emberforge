"""Checks the API contract without the model.

Before coding (`check_spec`): the generated OpenAPI document is valid, declares the error
responses its operations can produce, defines the security it uses, and every acceptance
criterion points at real endpoints.

After coding (added in step 5): the running app's endpoints match the locked spec.
"""
from __future__ import annotations

from typing import Any

from openapi_spec_validator import OpenAPIV30SpecValidator, OpenAPIV31SpecValidator

from ..schemas import SpecBundle, SpecCheck

METHODS = ("get", "post", "put", "patch", "delete")
MAX_SCHEMA_ERRORS = 5


def operations(openapi: dict[str, Any]):
    """Yield (method, path, operation) for every operation, method upper-cased."""
    for path, item in (openapi.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        for method in METHODS:
            op = item.get(method)
            if isinstance(op, dict):
                yield method.upper(), path, op


def _schema_errors(openapi: dict[str, Any]) -> list[str]:
    version = str(openapi.get("openapi", ""))
    if version.startswith("3.1"):
        validator = OpenAPIV31SpecValidator(openapi)
    elif version.startswith("3.0"):
        validator = OpenAPIV30SpecValidator(openapi)
    else:
        return [f"'openapi' must be 3.0.x or 3.1.x, got {version!r}"]
    errors = []
    for err in validator.iter_errors():
        where = "/".join(str(p) for p in err.absolute_path) or "(root)"
        errors.append(f"invalid OpenAPI at {where}: {err.message.splitlines()[0]}")
        if len(errors) >= MAX_SCHEMA_ERRORS:
            break
    return errors


def _uses_security(op: dict, global_security: list) -> list[dict]:
    """The security requirements that apply to an operation (operation overrides global)."""
    return op["security"] if "security" in op else global_security


def check_spec(bundle: SpecBundle) -> SpecCheck:
    spec = bundle.openapi
    problems = _schema_errors(spec)
    warnings: list[str] = []
    if problems:
        return SpecCheck(problems=problems)  # the rest assumes a well-formed document

    schemes = set(((spec.get("components") or {}).get("securitySchemes") or {}).keys())
    global_security = spec.get("security") or []
    ops = list(operations(spec))
    if not ops:
        problems.append("the spec defines no operations")

    for method, path, op in ops:
        name = f"{method} {path}"
        codes = {str(c) for c in (op.get("responses") or {})}
        if not any(c.startswith("2") for c in codes):
            problems.append(f"{name}: declares no 2xx success response")
        security = _uses_security(op, global_security)
        for requirement in security:
            for scheme in requirement:
                if scheme not in schemes:
                    problems.append(f"{name}: uses security scheme {scheme!r}, which is not defined "
                                    "in components.securitySchemes")
        if security and "401" not in codes:
            problems.append(f"{name}: is protected but does not declare a 401 response")
        params = [p for p in op.get("parameters", []) if isinstance(p, dict)]
        if "{" in path and "404" not in codes:
            problems.append(f"{name}: has a path parameter but does not declare a 404 response")
        takes_input = bool(params) or "requestBody" in op
        if takes_input and not ({"400", "422"} & codes):
            problems.append(f"{name}: takes input but declares neither a 400 nor a 422 response")

    known = {f"{m} {p}" for m, p, _ in ops}
    seen_ids: set[str] = set()
    covered: set[str] = set()
    for c in bundle.criteria:
        if c.id in seen_ids:
            problems.append(f"{c.id}: duplicate criterion id")
        seen_ids.add(c.id)
        if not c.endpoints:
            problems.append(f"{c.id}: is not linked to any endpoint")
        for ep in c.endpoints:
            normalized = " ".join(ep.split())
            method, _, path = normalized.partition(" ")
            normalized = f"{method.upper()} {path}"
            if normalized not in known:
                problems.append(f"{c.id}: refers to {ep!r}, which is not in the spec")
            covered.add(normalized)

    for ep in sorted(known - covered):
        warnings.append(f"{ep}: no acceptance criterion covers this endpoint")
    return SpecCheck(problems=problems, warnings=warnings)
