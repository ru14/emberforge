"""RepairForge: ask the model to fix failing tests by changing app code, never the tests.

Guardrails (enforced here, not trusted to the model):
  * only existing-or-new `.py` files inside the app folder may be written;
  * no test files, no Dockerfile, no requirements, no paths outside the app folder;
  * every change is saved as a unified diff for the report.
"""
from __future__ import annotations

import difflib
from pathlib import Path, PurePosixPath

from .gateway import Gateway

MAX_FAILURES_IN_PROMPT = 6
MAX_SOURCE_CHARS = 40_000


class PatchRejected(ValueError):
    pass


SYSTEM = """You repair a Python FastAPI service so that its failing API tests pass.
Rules:
- Change application code only. You cannot see or change the tests; do not try to.
- Keep the public API (paths, methods, field names) unless a test proves it is wrong.
- Return JSON only: {"explanation": "<one paragraph>", "files": [{"path": "<relative .py path>", "content": "<full new file>"}]}
- Include only files you changed, each with its complete new content."""


def check_path(app_dir: Path, rel: str) -> Path:
    p = PurePosixPath(rel)
    if p.is_absolute() or ".." in p.parts or not rel:
        raise PatchRejected(f"{rel!r}: path must be relative and inside the app")
    if p.suffix != ".py":
        raise PatchRejected(f"{rel!r}: only .py files may be changed")
    if any(part in ("tests", "test") for part in p.parts) or p.name.startswith("test_") \
            or p.name == "conftest.py":
        raise PatchRejected(f"{rel!r}: test files may not be changed")
    target = (app_dir / rel).resolve()
    if app_dir.resolve() not in target.parents:
        raise PatchRejected(f"{rel!r}: resolves outside the app folder")
    return target


def apply_patch(app_dir: Path, files: list[dict]) -> str:
    """Validate every file first, then write them all. Returns a unified diff."""
    if not files:
        raise PatchRejected("patch changes no files")
    targets = [(check_path(app_dir, f["path"]), f["path"], f["content"]) for f in files]
    diff = []
    for target, rel, content in targets:
        old = target.read_text() if target.exists() else ""
        diff += difflib.unified_diff(old.splitlines(True), content.splitlines(True),
                                     f"a/{rel}", f"b/{rel}")
    for target, _, content in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    return "".join(diff)


def _sources(app_dir: Path) -> str:
    parts, total = [], 0
    for f in sorted(app_dir.rglob("*.py")):
        text = f.read_text()
        total += len(text)
        if total > MAX_SOURCE_CHARS:
            break
        parts.append(f"### {f.relative_to(app_dir).as_posix()}\n```python\n{text}\n```")
    return "\n\n".join(parts)


def _failures(results: dict) -> str:
    failed = [t for t in results["tests"] if t["outcome"] in ("failed", "error")]
    return "\n\n".join(f"- [{t['kind']}] {t['id']}\n{t['message'][:1500]}"
                       for t in failed[:MAX_FAILURES_IN_PROMPT])


def repair(gateway: Gateway, *, run_id: str, app_dir: Path, requirements: str,
           results: dict, round_no: int) -> dict:
    user = (f"Requirements:\n{requirements or '(none given)'}\n\n"
            f"Failing tests ({results['failed']} of {results['total']}):\n{_failures(results)}\n\n"
            f"Application source:\n{_sources(app_dir)}")
    answer = gateway.chat_json(run_id=run_id, stage=f"repair-{round_no}", system=SYSTEM,
                               user=user, max_tokens=4096)
    diff = apply_patch(app_dir, answer.get("files", []))
    return {"round": round_no, "explanation": answer.get("explanation", ""), "diff": diff}
