"""Run a test suite against a live API and write a machine-readable results file."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).parent


def _pytest(module: Path, env_extra: dict, junit: Path, cwd: Path, timeout: int) -> str:
    env = {**os.environ, **env_extra}
    cmd = [sys.executable, "-m", "pytest", str(module), "-q", "-p", "no:cacheprovider",
           "--noconftest", "-c", os.devnull, "--rootdir", str(cwd),
           f"--junitxml={junit}", "-o", "junit_family=xunit2"]
    proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    return proc.stdout[-6000:] + proc.stderr[-2000:]


def clean_message(raw: str) -> str:
    """Keep the readable parts of a failure (Schemathesis summaries, curl repro), drop tracebacks."""
    lines = [ln.lstrip(" |+-").rstrip() if ln.lstrip().startswith(("|", "+")) else ln.rstrip()
             for ln in raw.splitlines()]
    keep, inside = [], False
    for ln in lines:
        if ln.startswith(("Schemathesis found", "Hypothesis found")):
            inside = True
        if inside or ln.startswith(("AssertionError", "step ")):
            if not ln.startswith(("File ", "Traceback", "Exception Group Traceback", "raise ", "^")):
                keep.append(ln)
        if ln.startswith("curl "):
            inside = False
    text = "\n".join(l for l in keep if l.strip()) or raw.splitlines()[0] if raw.strip() else ""
    return text[:3000]


def _parse_junit(path: Path, kind: str) -> list[dict]:
    if not path.exists():
        return []
    tests = []
    for case in ET.parse(path).getroot().iter("testcase"):
        name = case.get("name", "")
        test_id = name[name.find("[") + 1:-1] if "[" in name else name
        outcome, message = "passed", ""
        for tag in ("failure", "error"):
            node = case.find(tag)
            if node is not None:
                outcome = "failed" if tag == "failure" else "error"
                message = clean_message((node.get("message") or "") + "\n" + (node.text or ""))
        if case.find("skipped") is not None:
            outcome = "skipped"
        tests.append({"id": test_id, "kind": kind, "outcome": outcome, "message": message})
    return tests


def run_suite(*, name: str, base_url: str, scenarios: list[dict], out_dir: Path,
              include_schema: bool, auth: dict | None = None, max_examples: int = 25,
              timeout: int = 600) -> dict:
    """Run spec tests (optional) and the given scenarios; write {out_dir}/{name}.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tests: list[dict] = []
    logs: dict[str, str] = {}

    if include_schema:
        env = {"EF_BASE_URL": base_url, "EF_MAX_EXAMPLES": str(max_examples)}
        if auth:
            env |= {"EF_AUTH_HEADER": auth["header"], "EF_AUTH_VALUE": auth["value"]}
        junit = out_dir / f"{name}-schema.xml"
        logs["schema"] = _pytest(HERE / "_pytest_schema.py", env, junit, out_dir, timeout)
        tests += _parse_junit(junit, "schema")

    if scenarios:
        sc_file = out_dir / f"{name}-scenarios.json"
        sc_file.write_text(json.dumps(scenarios, indent=2))
        junit = out_dir / f"{name}-scenarios.xml"
        env = {"EF_BASE_URL": base_url, "EF_SCENARIOS": str(sc_file)}
        logs["scenarios"] = _pytest(HERE / "_pytest_scenarios.py", env, junit, out_dir, timeout)
        tests += _parse_junit(junit, "scenario")

    passed = sum(t["outcome"] == "passed" for t in tests)
    failed = sum(t["outcome"] in ("failed", "error") for t in tests)
    result = {
        "suite": name,
        "base_url": base_url,
        "total": len(tests),
        "passed": passed,
        "failed": failed,
        "pass_rate": round(passed / len(tests), 4) if tests else 0.0,
        "tests": tests,
    }
    if not tests:
        result["runner_output"] = logs  # nothing parsed: keep the raw output to debug
    (out_dir / f"{name}.json").write_text(json.dumps(result, indent=2))
    return result
