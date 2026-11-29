"""SpecForge: plain-English requirements -> OpenAPI spec + numbered acceptance criteria.

One model call. The result is checked without the model (validation/contract_validator.py);
if it fails, SpecForge retries once with the problems listed, then gives up.
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml
from pydantic import ValidationError

from .gateway import Gateway
from .schemas import RequirementCheck, Requirements, SpecBundle, SpecCheck, complete_checklist
from .validation.contract_validator import check_criteria, check_document

PROMPTS = Path(__file__).parent / "prompts"
MAX_ATTEMPTS = 2
MAX_OUTPUT_TOKENS = 16000  # real specs use ~6,000 incl. reasoning; also caps a runaway answer


def load_requirements(path: Path) -> Requirements:
    path = Path(path)
    text = path.read_text().strip()
    if not text:
        raise ValueError(f"{path} is empty")
    return Requirements(text=text, source=str(path))


SIBLING_KEYS = ("criteria", "assumptions", "gaps", "requirements_check")
CRITERIA_OUTPUT_TOKENS = 16000


def _split_answer(answer: object) -> tuple[dict | None, dict]:
    """(OpenAPI document, criteria/assumptions/gaps found alongside it).

    Accepts the document itself, or {"openapi": {document}, "criteria": ...}, including the
    case where the model nested criteria, assumptions or gaps inside the document.
    """
    if not isinstance(answer, dict):
        return None, {}
    if isinstance(answer.get("openapi"), dict):
        doc, extras = dict(answer["openapi"]), {k: v for k, v in answer.items() if k in SIBLING_KEYS}
    else:
        doc, extras = dict(answer), {}
    for k in SIBLING_KEYS:
        if k in doc:
            extras.setdefault(k, doc.pop(k))
    return doc, extras


DOCUMENT_KEYS = {"openapi", "info", "components", "paths", "security", "tags", "servers",
                 "externalDocs", "webhooks", "jsonSchemaDialect"}


def _rescue_leaked_schemas(doc: dict) -> dict:
    """Move schemas that ended up at the top level (a nesting slip) back into components.schemas."""
    leaked = {k: v for k, v in doc.items() if k not in DOCUMENT_KEYS and isinstance(v, dict)
              and ({"type", "properties", "$ref", "allOf", "anyOf", "oneOf"} & set(v))}
    if not leaked:
        return doc
    doc = {k: v for k, v in doc.items() if k not in leaked}
    components = dict(doc.get("components") or {})
    components["schemas"] = {**leaked, **(components.get("schemas") or {})}
    return {**doc, "components": components}


def _as_json_types(doc: dict) -> dict:
    """YAML turns `200:` into the number 200 and `1.0` into a float; OpenAPI wants strings."""
    doc = json.loads(json.dumps(doc, default=str))  # JSON object keys are always strings
    for key in ("openapi",):
        if key in doc:
            doc[key] = str(doc[key])
    if isinstance(doc.get("info"), dict) and "version" in doc["info"]:
        doc["info"]["version"] = str(doc["info"]["version"])
    return doc


def _parse_document(answer: object):
    doc, extras = _split_answer(answer)
    if doc is not None:
        doc = _rescue_leaked_schemas(_as_json_types(doc))
    if doc is None:
        return None, ["the answer must be the OpenAPI document as a JSON object"]
    if not isinstance(doc.get("paths"), dict) or not doc["paths"]:
        return None, ['the document has no "paths": every endpoint in the requirements must be '
                      'defined under "paths"']
    check = check_document(doc)
    return (doc, extras, check), check.problems


def _parse_criteria(doc: dict):
    def parse(answer: object):
        _, extras = _split_answer({"openapi": {}, **answer} if isinstance(answer, dict) else answer)
        # The checklist must never block a build: drop malformed entries ("not assessed" later).
        if isinstance(extras.get("requirements_check"), list):
            kept = []
            for item in extras["requirements_check"]:
                try:
                    kept.append(RequirementCheck.model_validate(item))
                except ValidationError:
                    pass
            extras["requirements_check"] = kept
        elif "requirements_check" in extras:
            extras["requirements_check"] = []
        try:
            bundle = SpecBundle.model_validate({"openapi": doc, **extras})
        except ValidationError as exc:
            return None, ['the answer must be {"criteria": [...], "assumptions": [...], "gaps": [...]}',
                          *(f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}"
                            for e in exc.errors()[:10])]
        check = check_criteria(doc, bundle.criteria)
        return (bundle, check), check.problems
    return parse


def generate_spec(gateway: Gateway, *, run_id: str, requirements: Requirements,
                  max_attempts: int = MAX_ATTEMPTS) -> tuple[SpecBundle, SpecCheck]:
    """Return a spec and criteria that pass the contract check, or raise ContractViolation.

    Two calls, each checked and retried on its own: the OpenAPI document (as YAML), then the
    criteria, assumptions and gaps (as JSON) written against it. On larger APIs a single big
    JSON answer made the model miscount braces (schemas leaking to the top level, "paths"
    lost) or loop on whitespace in JSON output mode; YAML nests by indentation instead. If the
    first answer already carries valid criteria, the second call is skipped.
    """
    reqs = f"Requirements:\n\n{requirements.text}"
    doc, extras, doc_check = gateway.ask_checked(
        run_id=run_id, stage="spec", label="SpecForge", system=(PROMPTS / "spec.md").read_text(),
        user=reqs, parse=_parse_document, max_attempts=max_attempts, max_tokens=MAX_OUTPUT_TOKENS,
        answer_format="yaml")

    if extras.get("criteria"):
        found, problems = _parse_criteria(doc)(extras)
        if found is not None and not problems:
            bundle, crit_check = found
            return bundle, SpecCheck(warnings=doc_check.warnings + crit_check.warnings)

    bundle, crit_check = gateway.ask_checked(
        run_id=run_id, stage="criteria", label="SpecForge (criteria)",
        system=(PROMPTS / "criteria.md").read_text(),
        user=f"{reqs}\n\nOpenAPI contract:\n{json.dumps(doc, indent=1)}",
        parse=_parse_criteria(doc), max_attempts=max_attempts, max_tokens=CRITERIA_OUTPUT_TOKENS)
    return bundle, SpecCheck(warnings=doc_check.warnings + crit_check.warnings)


def save_spec(bundle: SpecBundle, check: SpecCheck, run_dir: Path) -> None:
    """Write spec.yaml, criteria.json and spec-check.json into the run folder."""
    run_dir = Path(run_dir)
    (run_dir / "spec.yaml").write_text(yaml.safe_dump(bundle.openapi, sort_keys=False, allow_unicode=True))
    (run_dir / "criteria.json").write_text(
        json.dumps([c.model_dump() for c in bundle.criteria], indent=2))
    (run_dir / "spec-check.json").write_text(check.model_dump_json(indent=2))
    (run_dir / "requirements-review.json").write_text(json.dumps(
        {"assumptions": bundle.assumptions, "gaps": bundle.gaps,
         "checklist": [c.model_dump() for c in complete_checklist(bundle.requirements_check)]}, indent=2))
