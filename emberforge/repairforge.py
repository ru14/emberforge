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
MAX_LOG_CHARS = 4_000
# Reasoning tokens count towards the output limit, so leave room for both reasoning and a
# complete file. At $0.50 per million output tokens this is under a cent even if all used.
MAX_OUTPUT_TOKENS = 16_000

SYSTEM = """You repair a Python FastAPI service so that its failing API tests pass.
Rules:
- Change application code only. You cannot see or change the tests; do not try to.
- Keep the public API (paths, methods, field names) unless a test proves it is wrong.
- Return JSON only: {"explanation": "<one paragraph>", "files": [{"path": "<relative .py path>", "content": "<full new file>"}]}
- Include only files you changed, each with its complete new content.
- main.py must keep creating the app as `app = FastAPI(...)` at module level.
- Do not add global exception handlers that change FastAPI's status codes. If a test reports
  an undocumented status code from FastAPI itself (such as 400 for a body that is not valid
  JSON), declare it in that route's `responses={...}` instead.
- Import only from fastapi, pydantic, starlette, typing, typing_extensions and these standard
  modules: datetime, enum, uuid, re, decimal, dataclasses, collections, itertools, functools,
  math, threading, secrets, hmac, hashlib, string, copy, operator, http, json, time.
- No file, network, process or environment access; no eval, exec, compile, open or __import__;
  no dunder attributes such as __class__ or __globals__. Patches that break these rules are
  rejected without being applied."""


def _sources(app_dir: Path) -> str:
    parts, total = [], 0
    for f in sorted(app_dir.rglob("*.py")):
        text = f.read_text()
        total += len(text)
        if total > MAX_SOURCE_CHARS:
            break
        parts.append(f"### {f.relative_to(app_dir).as_posix()}\n```python\n{text}\n```")
    return "\n\n".join(parts)


def server_errors(log: str, limit: int = MAX_LOG_CHARS) -> str:
    """The distinct Python tracebacks in a server log, most useful part first.

    A test only sees "500 Internal Server Error"; the cause is in the app's own log.
    """
    blocks, current = [], []
    for line in log.splitlines():
        if line.startswith("Traceback (most recent call last)"):
            current = [line]
        elif current:
            current.append(line)
            if line and not line.startswith((" ", "\t")) and not line.startswith("Traceback"):
                blocks.append("\n".join(current))  # the final "SomeError: message" line
                current = []
    seen, distinct = set(), []
    for block in blocks:
        key = block.splitlines()[-1]
        if key not in seen:
            seen.add(key)
            distinct.append(block)
    text = "\n\n".join(distinct)
    return text[-limit:] if len(text) > limit else text


def _failures(results: SuiteResult) -> str:
    return "\n\n".join(f"- [{t.kind}] {t.id}\n{t.message[:1500]}"
                       for t in results.failures()[:MAX_FAILURES_IN_PROMPT])


def repair(gateway: Gateway, *, run_id: str, app_dir: Path, requirements: str,
           results: SuiteResult, round_no: int, server_log: str = "",
           rejected: str = "") -> RepairOutcome:
    errors = server_errors(server_log)
    user = (f"Requirements:\n{requirements or '(none given)'}\n\n"
            + (f"{rejected}\n\n" if rejected else "")
            + f"Failing tests ({results.failed} of {results.total}):\n{_failures(results)}\n\n"
            + (f"Errors in the server log while the tests ran:\n{errors}\n\n" if errors else "")
            + f"Application source:\n{_sources(app_dir)}")
    try:
        answer = gateway.chat_json(run_id=run_id, stage=f"repair-{round_no}", system=SYSTEM,
                                   user=user, max_tokens=MAX_OUTPUT_TOKENS)
    except ValueError as exc:  # includes json.JSONDecodeError
        raise PatchRejected(f"model did not return valid JSON: {exc}") from exc
    try:
        patch = Patch.model_validate(answer)
    except ValidationError as exc:
        raise PatchRejected(f"model returned a malformed patch: {exc.error_count()} problem(s)") from exc
    diff = apply_patch(app_dir, patch.files)
    return RepairOutcome(round=round_no, explanation=patch.explanation, diff=diff)
