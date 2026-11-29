"""`emberforge serve <run id>`: run a build's verified API in the sandbox for manual requests.

The app runs in the same locked-down Docker sandbox as the tests (no internet, reachable only
from this machine). FastAPI's own interactive page at /docs, which is FastAPI's Swagger UI and
not part of EmberForge, lets you send requests by hand, so no separate API client is needed.
The test logins are the fixed tokens test-token-alice and test-token-bob.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

from .orchestrator import make_sandbox


def serve(run_dir: Path, *, sandbox: str = "docker", minutes: float = 30,
          log: Callable[[str], None] = print, wait: Callable[[float], None] = time.sleep) -> str:
    run_dir = Path(run_dir)
    app_dir = run_dir / "final" if (run_dir / "final").exists() else run_dir / "app"
    if not (app_dir / "main.py").exists():
        raise FileNotFoundError(f"{run_dir} has no app to serve")
    box = make_sandbox(sandbox, app_dir)
    base = box.start()
    try:
        log(f"Serving {app_dir} at {base}")
        log(f"Interactive docs (FastAPI's Swagger UI): {base}/docs")
        log('Test logins: "Authorize" with test-token-alice or test-token-bob')
        log(f"Stops after {minutes:g} minutes or Ctrl-C.")
        try:
            wait(minutes * 60)
        except KeyboardInterrupt:
            pass
    finally:
        box.stop()
        log("Stopped; the sandbox was removed.")
    return base
