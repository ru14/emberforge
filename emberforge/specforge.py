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
from .schemas import Requirements, SpecBundle, SpecCheck
from .validation.contract_validator import check_spec

PROMPTS = Path(__file__).parent / "prompts"
MAX_ATTEMPTS = 2
MAX_OUTPUT_TOKENS = 16000  # reasoning counts towards this; one 8000 attempt was cut off


def load_requirements(path: Path) -> Requirements:
    path = Path(path)
    text = path.read_text().strip()
    if not text:
        raise ValueError(f"{path} is empty")
    return Requirements(text=text, source=str(path))


def _parse(answer: object) -> tuple[tuple[SpecBundle, SpecCheck] | None, list[str]]:
    try:
        bundle = SpecBundle.model_validate(answer)
    except ValidationError as exc:
        return None, ["the answer does not match the required JSON shape",
                      *(f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}"
                        for e in exc.errors()[:10])]
    check = check_spec(bundle)
    return (bundle, check), check.problems


def generate_spec(gateway: Gateway, *, run_id: str, requirements: Requirements,
                  max_attempts: int = MAX_ATTEMPTS) -> tuple[SpecBundle, SpecCheck]:
    """Return a spec that passes the contract check, or raise ContractViolation."""
    return gateway.ask_checked(
        run_id=run_id, stage="spec", label="SpecForge",
        system=(PROMPTS / "spec.md").read_text(),
        user=f"Requirements:\n\n{requirements.text}",
        parse=_parse, max_attempts=max_attempts, max_tokens=MAX_OUTPUT_TOKENS)


def save_spec(bundle: SpecBundle, check: SpecCheck, run_dir: Path) -> None:
    """Write spec.yaml, criteria.json and spec-check.json into the run folder."""
    run_dir = Path(run_dir)
    (run_dir / "spec.yaml").write_text(yaml.safe_dump(bundle.openapi, sort_keys=False, allow_unicode=True))
    (run_dir / "criteria.json").write_text(
        json.dumps([c.model_dump() for c in bundle.criteria], indent=2))
    (run_dir / "spec-check.json").write_text(check.model_dump_json(indent=2))
    (run_dir / "requirements-review.json").write_text(json.dumps(
        {"assumptions": bundle.assumptions, "gaps": bundle.gaps}, indent=2))
