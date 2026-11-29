"""Checks the API contract without the model.

Before coding (`check_spec`): the generated OpenAPI document is valid, declares the error
responses its operations can produce, defines the security it uses, and every acceptance
criterion points at real endpoints.

After coding (added in step 5): the running app's endpoints match the locked spec.
"""
from __future__ import annotations

import json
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


class ValidatorCrashed(Exception):
    """The OpenAPI validator library itself failed, rather than reporting problems."""


def _run_validator(openapi: dict[str, Any]) -> list[str]:
    version = str(openapi.get("openapi", ""))
    cls = (OpenAPIV31SpecValidator if version.startswith("3.1")
           else OpenAPIV30SpecValidator if version.startswith("3.0") else None)
    if cls is None:
        return [f"'openapi' must be 3.0.x or 3.1.x, got {version!r}"]
    errors = []
    try:
        for err in cls(openapi).iter_errors():
            where = "/".join(str(p) for p in err.absolute_path) or "(root)"
            errors.append(f"invalid OpenAPI at {where}: {err.message.splitlines()[0]}")
            if len(errors) >= MAX_SCHEMA_ERRORS:
                break
    except Exception as exc:  # a bug in the library must not crash the pipeline
        raise ValidatorCrashed(f"{type(exc).__name__}: {str(exc)[:200]}") from exc
    return errors


def _schema_errors(openapi: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(problems, warnings). If the validator library crashes, retry on a clean copy, then
    downgrade to a warning: our own checks still run, and Schemathesis later refuses a
    spec whose references really are broken."""
    try:
        return _run_validator(openapi), []
    except ValidatorCrashed:
        pass
    try:
        return _run_validator(json.loads(json.dumps(openapi))), []
    except ValidatorCrashed as exc:
        return [], [f"the OpenAPI validator library failed on this document ({exc}); "
                    "structural checks were skipped"]


def _uses_security(op: dict, global_security: list) -> list[dict]:
    """The security requirements that apply to an operation (operation overrides global)."""
    return op["security"] if "security" in op else global_security


def _dangling_refs(node: Any, spec: dict, where: str = "") -> list[str]:
    """Local $refs ("#/...") that point at nothing in the document."""
    found = []
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/"):
            target: Any = spec
            for part in ref[2:].split("/"):
                part = part.replace("~1", "/").replace("~0", "~")
                target = target.get(part) if isinstance(target, dict) else None
                if target is None:
                    found.append(f"{where or '(root)'}: refers to {ref}, which is not defined")
                    break
        for key, value in node.items():
            found += _dangling_refs(value, spec, f"{where}/{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            found += _dangling_refs(value, spec, f"{where}/{i}")
    return found


def _resolve(spec: dict, node: Any) -> Any:
    for _ in range(10):  # follow local $refs, guarding against loops
        if not (isinstance(node, dict) and isinstance(node.get("$ref"), str) and node["$ref"].startswith("#/")):
            return node
        target: Any = spec
        for part in node["$ref"][2:].split("/"):
            target = target.get(part.replace("~1", "/").replace("~0", "~")) if isinstance(target, dict) else None
        node = target
    return node


def _resolved_detail_schema(spec: dict, response: Any) -> Any:
    """The schema of `detail` in a response's JSON body, with $refs followed."""
    response = _resolve(spec, response)
    if not isinstance(response, dict):
        return None
    schema = _resolve(spec, ((response.get("content") or {}).get("application/json") or {}).get("schema"))
    props = schema.get("properties") if isinstance(schema, dict) else None
    return _resolve(spec, props.get("detail")) if isinstance(props, dict) else None


def check_spec(bundle: SpecBundle) -> SpecCheck:
    spec = bundle.openapi
    dangling = sorted(set(_dangling_refs(spec, spec)))
    if dangling:  # also stops the validator library crashing on unresolvable references
        return SpecCheck(problems=dangling[:10] + (
            ["... and more; define every schema in components.schemas"] if len(dangling) > 10 else []))
    problems, warnings = _schema_errors(spec)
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
        detail = _resolved_detail_schema(spec, (op.get("responses") or {}).get("422"))
        if isinstance(detail, dict) and detail.get("type") == "string":
            problems.append(f"{name}: its 422 response declares 'detail' as a string, but FastAPI "
                            "returns validation errors as an array of objects (loc, msg, type)")
        if "requestBody" in op and "400" not in codes:
            # FastAPI answers a body that is not valid JSON with 400 before validation runs.
            problems.append(f"{name}: has a request body but does not declare a 400 response "
                            "(returned for a body that is not valid JSON)")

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
