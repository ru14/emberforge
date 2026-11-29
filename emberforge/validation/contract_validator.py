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
    """The whole contract: the OpenAPI document, then the criteria against it."""
    doc = check_document(bundle.openapi)
    if not doc.ok:
        return doc
    crit = check_criteria(bundle.openapi, bundle.criteria)
    return SpecCheck(problems=crit.problems, warnings=doc.warnings + crit.warnings)


def check_document(spec: dict) -> SpecCheck:
    """The OpenAPI document on its own: structure, error responses, security, references."""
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
        for code in ("204", "304"):
            if _json_schema(spec, (op.get("responses") or {}).get(code)) is not None:
                problems.append(f"{name}: its {code} response declares a body, but a {code} response "
                                "never has one; remove the content or use 200")
        if "requestBody" in op and "400" not in codes:
            # FastAPI answers a body that is not valid JSON with 400 before validation runs.
            problems.append(f"{name}: has a request body but does not declare a 400 response "
                            "(returned for a body that is not valid JSON)")

    return SpecCheck(problems=problems, warnings=warnings)


def check_criteria(spec: dict, criteria: list) -> SpecCheck:
    """Acceptance criteria against a document that has already passed check_document."""
    problems: list[str] = []
    warnings: list[str] = []
    if not criteria:
        return SpecCheck(problems=["there are no acceptance criteria"])
    known = {f"{m} {p}" for m, p, _ in operations(spec)}
    seen_ids: set[str] = set()
    covered: set[str] = set()
    for c in criteria:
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


# After coding: does the running app still match the locked spec? -------------------------

CONTRACT_ERROR_CODES = ("401", "403", "404")  # behaviour the tests rely on being declared


def _types(spec: dict, schema: Any) -> set[str]:
    """JSON types a schema allows, ignoring null (FastAPI writes Optional as anyOf [T, null])."""
    schema = _resolve(spec, schema)
    if not isinstance(schema, dict):
        return set()
    if "type" in schema:
        t = schema["type"]
        return set(t if isinstance(t, list) else [t]) - {"null"}
    found: set[str] = set()
    for key in ("anyOf", "oneOf", "allOf"):
        for sub in schema.get(key) or []:
            found |= _types(spec, sub)
    return found


def _object(spec: dict, schema: Any) -> tuple[dict, set[str], bool]:
    """(properties, required, is_array) of a JSON body schema; arrays are unwrapped to items."""
    schema = _resolve(spec, schema)
    is_array = isinstance(schema, dict) and "array" in _types(spec, schema)
    if is_array:
        schema = _resolve(spec, schema.get("items"))
    if not isinstance(schema, dict):
        return {}, set(), is_array
    props = {k: _resolve(spec, v) for k, v in (schema.get("properties") or {}).items()}
    return props, set(schema.get("required") or []), is_array


def _json_schema(spec: dict, container: Any) -> Any:
    container = _resolve(spec, container)
    if not isinstance(container, dict):
        return None
    return ((container.get("content") or {}).get("application/json") or {}).get("schema")


def _compare_fields(where: str, locked: dict, lspec: dict, live: dict, vspec: dict) -> list[str]:
    diffs = []
    for name, lschema in locked.items():
        if name not in live:
            diffs.append(f"{where}: field {name!r} is missing")
            continue
        want, got = _types(lspec, lschema), _types(vspec, live[name])
        if want and got and not (want & got):
            diffs.append(f"{where}: field {name!r} is {'/'.join(sorted(got))}, "
                         f"the spec says {'/'.join(sorted(want))}")
            continue
        lrules, vrules = _limits(lspec, lschema), _limits(vspec, live[name])
        for key in sorted(set(lrules) & set(vrules)):  # only limits both declare: a change, not an omission
            if key == "enum" and set(map(str, lrules[key])) != set(map(str, vrules[key])):
                diffs.append(f"{where}: field {name!r} allows {sorted(map(str, vrules[key]))}, "
                             f"the spec says {sorted(map(str, lrules[key]))}")
            elif key != "enum" and lrules[key] != vrules[key]:
                diffs.append(f"{where}: field {name!r} has {key} {vrules[key]}, the spec says {lrules[key]}")
    return diffs


LIMIT_KEYS = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength", "enum")


def _limits(spec: dict, schema: Any) -> dict:
    """The declared limits of a field, looking inside a nullable anyOf/oneOf branch."""
    schema = _resolve(spec, schema)
    if not isinstance(schema, dict):
        return {}
    found = {k: schema[k] for k in LIMIT_KEYS if k in schema and not isinstance(schema[k], bool)}
    for key in ("anyOf", "oneOf"):
        for sub in schema.get(key) or []:
            sub = _resolve(spec, sub)
            if isinstance(sub, dict) and sub.get("type") != "null":
                found.update({k: sub[k] for k in LIMIT_KEYS if k in sub and k not in found
                              and not isinstance(sub[k], bool)})
    return found


def compare_operation(method: str, path: str, lop: dict, lspec: dict, vop: dict, vspec: dict) -> list[str]:
    """Differences between one locked operation and the same operation in the running app."""
    diffs: list[str] = []
    lcodes = {str(c) for c in (lop.get("responses") or {})}
    vcodes = {str(c) for c in (vop.get("responses") or {})}

    success = sorted(c for c in lcodes if c.startswith("2"))
    if success and success[0] not in vcodes:
        diffs.append(f"returns {', '.join(sorted(c for c in vcodes if c.startswith('2'))) or 'no 2xx'}, "
                     f"the spec says {success[0]}")
    for code in CONTRACT_ERROR_CODES:
        if code in lcodes and code not in vcodes:
            diffs.append(f"does not declare the {code} response the spec requires")

    if _uses_security(lop, lspec.get("security") or []) and not _uses_security(vop, vspec.get("security") or []):
        diffs.append("does not require authentication, the spec does")

    lparams = {p.get("name"): p for p in lop.get("parameters", []) if isinstance(p, dict) and p.get("in") == "path"}
    vparams = {p.get("name"): p for p in vop.get("parameters", []) if isinstance(p, dict) and p.get("in") == "path"}
    for name, lp in lparams.items():
        want, got = _types(lspec, lp.get("schema")), _types(vspec, (vparams.get(name) or {}).get("schema"))
        if name in vparams and want and got and not (want & got):
            diffs.append(f"path parameter {name!r} is {'/'.join(sorted(got))}, the spec says {'/'.join(sorted(want))}")

    if "requestBody" in lop:
        if "requestBody" not in vop:
            diffs.append("does not accept a request body, the spec defines one")
        else:
            lprops, lreq, _ = _object(lspec, _json_schema(lspec, lop["requestBody"]))
            vprops, vreq, _ = _object(vspec, _json_schema(vspec, vop["requestBody"]))
            diffs += _compare_fields("request body", lprops, lspec, vprops, vspec)
            extra_required = sorted((vreq - lreq) & set(lprops))
            if extra_required:
                diffs.append(f"request body requires {extra_required}, which the spec makes optional")

    if success and success[0] in vcodes and success[0] not in ("204", "304"):  # these never have a body
        lschema = _json_schema(lspec, (lop.get("responses") or {}).get(success[0]))
        vschema = _json_schema(vspec, (vop.get("responses") or {}).get(success[0]))
        if lschema is not None:
            lprops, _, larray = _object(lspec, lschema)
            vprops, _, varray = _object(vspec, vschema)
            if vschema is None:
                diffs.append(f"declares no JSON body for {success[0]}, the spec does")
            elif larray != varray:
                diffs.append(f"returns {'a list' if varray else 'an object'}, "
                             f"the spec says {'a list' if larray else 'an object'}")
            else:
                diffs += _compare_fields(f"{success[0]} response", lprops, lspec, vprops, vspec)
    return diffs


def check_running(locked: dict, live: dict) -> list:
    """One contract test per locked operation, plus one for endpoints the spec does not have."""
    from ..schemas import TestResult

    live_ops = {(m, p): op for m, p, op in operations(live)}
    results = []
    for method, path, lop in operations(locked):
        name = f"{method} {path}"
        vop = live_ops.pop((method, path), None)
        diffs = ["the endpoint is missing"] if vop is None else compare_operation(method, path, lop, locked, vop, live)
        results.append(TestResult(id=name, kind="contract", outcome="failed" if diffs else "passed",
                                  message="; ".join(diffs)))
    extras = sorted(f"{m} {p}" for m, p in live_ops)
    results.append(TestResult(id="no endpoints beyond the spec", kind="contract",
                              outcome="failed" if extras else "passed",
                              message=f"endpoints not in the spec: {', '.join(extras)}" if extras else ""))
    return results
