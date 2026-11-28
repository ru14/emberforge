"""RepairForge: ask the model to fix failing tests by changing app code, never the tests.

What the repair may touch is decided by validation/patch_validator.py, not by the model.
"""
from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError

from .exceptions import PatchRejected
from .gateway import Gateway
from .schemas import Patch, RepairOutcome, SuiteResult
from .validation.patch_validator import apply_patch

MAX_FAILURES_IN_PROMPT = 6
MAX_SOURCE_CHARS = 40_000

SYSTEM = """You repair a Python FastAPI service so that its failing API tests pass.
Rules:
- Change application code only. You cannot see or change the tests; do not try to.
- Keep the public API (paths, methods, field names) unless a test proves it is wrong.
- Return JSON only: {"explanation": "<one paragraph>", "files": [{"path": "<relative .py path>", "content": "<full new file>"}]}
- Include only files you changed, each with its complete new content."""


def _sources(app_dir: Path) -> str:
    parts, total = [], 0
    for f in sorted(app_dir.rglob("*.py")):
        text = f.read_text()
        total += len(text)
        if total > MAX_SOURCE_CHARS:
            break
        parts.append(f"### {f.relative_to(app_dir).as_posix()}\n```python\n{text}\n```")
    return "\n\n".join(parts)


def _failures(results: SuiteResult) -> str:
    return "\n\n".join(f"- [{t.kind}] {t.id}\n{t.message[:1500]}"
                       for t in results.failures()[:MAX_FAILURES_IN_PROMPT])


def repair(gateway: Gateway, *, run_id: str, app_dir: Path, requirements: str,
           results: SuiteResult, round_no: int) -> RepairOutcome:
    user = (f"Requirements:\n{requirements or '(none given)'}\n\n"
            f"Failing tests ({results.failed} of {results.total}):\n{_failures(results)}\n\n"
            f"Application source:\n{_sources(app_dir)}")
    try:
        answer = gateway.chat_json(run_id=run_id, stage=f"repair-{round_no}", system=SYSTEM,
                                   user=user, max_tokens=4096)
    except ValueError as exc:  # includes json.JSONDecodeError
        raise PatchRejected(f"model did not return valid JSON: {exc}") from exc
    try:
        patch = Patch.model_validate(answer)
    except ValidationError as exc:
        raise PatchRejected(f"model returned a malformed patch: {exc.error_count()} problem(s)") from exc
    diff = apply_patch(app_dir, patch.files)
    return RepairOutcome(round=round_no, explanation=patch.explanation, diff=diff)
