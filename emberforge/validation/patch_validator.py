"""Decides which files a repair may write, and applies a repair all-or-nothing.

These rules are enforced here, not trusted to the model:
  * only `.py` files inside the app folder may be written;
  * no test files, no Dockerfile, no requirements, no paths outside the app folder;
  * the new code passes the same static checks as CodeForge's first draft
    (validation/code_validator.py), and main.py must still create `app`;
  * every change is returned as a unified diff for the report.
"""
from __future__ import annotations

import difflib
from pathlib import Path, PurePosixPath

from ..exceptions import PatchRejected
from ..schemas import PatchFile
from .code_validator import check_code


def check_path(app_dir: Path, rel: str) -> Path:
    """Return the absolute target for `rel`, or raise PatchRejected."""
    p = PurePosixPath(rel)
    if not rel or p.is_absolute() or ".." in p.parts:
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


def apply_patch(app_dir: Path, files: list[PatchFile]) -> str:
    """Validate every file first, then write them all. Returns a unified diff."""
    if not files:
        raise PatchRejected("patch changes no files")
    targets = [(check_path(app_dir, f.path), f) for f in files]
    problems = [p for f in files
                for p in check_code(f.content, filename=f.path, require_app=(f.path == "main.py"))]
    if problems:
        raise PatchRejected("the patched code fails the code checks:\n" + "\n".join(problems[:10]))
    diff: list[str] = []
    for target, f in targets:
        old = target.read_text() if target.exists() else ""
        diff += difflib.unified_diff(old.splitlines(True), f.content.splitlines(True),
                                     f"a/{f.path}", f"b/{f.path}")
    for target, f in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f.content)
    return "".join(diff)
