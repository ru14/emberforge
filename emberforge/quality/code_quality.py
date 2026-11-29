"""Code quality of an app folder: lint (Ruff), security (Bandit), complexity (Radon).

All three read the files; nothing is imported or executed, so model-written code is safe
to analyse on the host. A tool that fails is recorded in `errors`, not guessed around.

Rules switched off, and why:
  E501  line too long: style only, and generated route decorators are long by nature
  B008  call in a default argument: this is how FastAPI's Depends(...) and Path(...) work
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from radon.complexity import cc_visit
from radon.metrics import mi_visit

from ..schemas import CodeQuality, Finding

RUFF_SELECT = "E,F,W,B"
RUFF_IGNORE = "E501,B008"
MAX_LISTED = 25


def _py_files(app_dir: Path) -> list[Path]:
    return sorted(p for p in Path(app_dir).rglob("*.py") if "__pycache__" not in p.parts)


def _ruff(files: list[Path], root: Path) -> list[Finding]:
    ruff = Path(sys.executable).parent / "ruff"
    r = subprocess.run([str(ruff), "check", "--isolated", "--select", RUFF_SELECT, "--ignore", RUFF_IGNORE,
                        "--output-format", "json", *map(str, files)], capture_output=True, text=True)
    if r.returncode not in (0, 1):
        raise RuntimeError(r.stderr.strip()[-300:] or "ruff failed")
    return [Finding(tool="ruff", code=d["code"] or "?", severity="lint",
                    file=str(Path(d["filename"]).relative_to(root)), line=d["location"]["row"],
                    message=d["message"]) for d in json.loads(r.stdout or "[]")]


def _bandit(files: list[Path], root: Path) -> list[Finding]:
    r = subprocess.run([sys.executable, "-m", "bandit", "-q", "-f", "json", *map(str, files)],
                       capture_output=True, text=True)
    if r.returncode not in (0, 1):
        raise RuntimeError(r.stderr.strip()[-300:] or "bandit failed")
    data = json.loads(r.stdout or "{}")
    return [Finding(tool="bandit", code=d["test_id"], severity=d["issue_severity"],
                    file=str(Path(d["filename"]).relative_to(root)), line=d["line_number"],
                    message=d["issue_text"]) for d in data.get("results", [])]


def analyze(app_dir: Path) -> CodeQuality:
    root = Path(app_dir).resolve()
    files = _py_files(root)
    q = CodeQuality(files=len(files))
    if not files:
        q.errors.append("no Python files found")
        return q
    sources = {f: f.read_text() for f in files}
    q.lines = sum(src.count("\n") + 1 for src in sources.values())

    lint: list[Finding] = []
    security: list[Finding] = []
    try:
        lint = _ruff(files, root)
    except Exception as exc:  # noqa: BLE001 - any tool failure is reported, not fatal
        q.errors.append(f"ruff: {exc}")
    try:
        security = _bandit(files, root)
    except Exception as exc:  # noqa: BLE001
        q.errors.append(f"bandit: {exc}")
    q.lint_issues, q.security_findings = len(lint), len(security)
    q.serious_security_findings = sum(f.severity in ("MEDIUM", "HIGH") for f in security)
    # Serious security findings are always listed; the rest fill the remaining space.
    serious = [f for f in security if f.severity in ("MEDIUM", "HIGH")]
    others = [f for f in security if f not in serious] + lint
    q.findings = serious + others[:max(0, MAX_LISTED - len(serious))]

    try:
        blocks = [b for src in sources.values() for b in cc_visit(src)]
        if blocks:
            worst = max(blocks, key=lambda b: b.complexity)
            q.max_complexity, q.worst_function = worst.complexity, worst.name
            q.avg_complexity = round(sum(b.complexity for b in blocks) / len(blocks), 2)
        q.maintainability = round(sum(mi_visit(src, True) for src in sources.values()) / len(sources), 1)
    except Exception as exc:  # noqa: BLE001 - e.g. a syntax error in a helper file
        q.errors.append(f"radon: {exc}")
    return q
