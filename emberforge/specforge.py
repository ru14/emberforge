"""SpecForge: plain-English requirements -> OpenAPI spec + numbered acceptance criteria.

One model call. The result is checked without the model (validation/contract_validator.py);
if it fails, SpecForge retries once with the problems listed, then gives up.
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml
from pydantic import ValidationError

from .exceptions import ContractViolation
from .gateway import Gateway
from .schemas import Requirements, SpecBundle, SpecCheck
from .validation.contract_validator import check_spec

PROMPTS = Path(__file__).parent / "prompts"
MAX_ATTEMPTS = 2
MAX_OUTPUT_TOKENS = 8000


def load_requirements(path: Path) -> Requirements:
    path = Path(path)
    text = path.read_text().strip()
    if not text:
        raise ValueError(f"{path} is empty")
    return Requirements(text=text, source=str(path))


def _parse(answer: object) -> tuple[SpecBundle | None, SpecCheck]:
    try:
        bundle = SpecBundle.model_validate(answer)
    except ValidationError as exc:
        problems = [f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}"
                    for e in exc.errors()[:10]]
        return None, SpecCheck(problems=["the answer does not match the required JSON shape", *problems])
    return bundle, check_spec(bundle)


def generate_spec(gateway: Gateway, *, run_id: str, requirements: Requirements,
                  max_attempts: int = MAX_ATTEMPTS) -> tuple[SpecBundle, SpecCheck]:
    """Return a spec that passes the contract check, or raise ContractViolation."""
    system = (PROMPTS / "spec.md").read_text()
    user = f"Requirements:\n\n{requirements.text}"
    check = SpecCheck()
    for attempt in range(1, max_attempts + 1):
        prompt = user if attempt == 1 else (
            f"{user}\n\nYour previous answer was rejected. Fix every problem below and return the "
            "complete corrected JSON:\n" + "\n".join(f"- {p}" for p in check.problems))
        try:
            answer = gateway.chat_json(run_id=run_id, stage=f"spec-{attempt}", system=system,
                                       user=prompt, max_tokens=MAX_OUTPUT_TOKENS)
        except ValueError as exc:  # not JSON at all
            bundle, check = None, SpecCheck(problems=[f"the answer is not valid JSON: {exc}"])
        else:
            bundle, check = _parse(answer)
        if bundle is not None and check.ok:
            return bundle, check
    raise ContractViolation(f"SpecForge gave up after {max_attempts} attempts:\n"
                            + "\n".join(f"- {p}" for p in check.problems))


def save_spec(bundle: SpecBundle, check: SpecCheck, run_dir: Path) -> None:
    """Write spec.yaml, criteria.json and spec-check.json into the run folder."""
    run_dir = Path(run_dir)
    (run_dir / "spec.yaml").write_text(yaml.safe_dump(bundle.openapi, sort_keys=False, allow_unicode=True))
    (run_dir / "criteria.json").write_text(
        json.dumps([c.model_dump() for c in bundle.criteria], indent=2))
    (run_dir / "spec-check.json").write_text(check.model_dump_json(indent=2))
