"""Run a generated API somewhere isolated and hand back its base URL.

DockerSandbox is the default and the only one meant for model-written code.
LocalSandbox runs the app as a plain process on this machine; it exists so the
pipeline can be developed without Docker, and must be opted into explicitly.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx

from .exceptions import SandboxError

CONTAINER_PORT = 8000

# OrbStack and Docker Desktop install the CLI here; a shell opened before the install
# may not have these on PATH yet.
for _extra in (Path.home() / ".orbstack" / "bin", Path("/usr/local/bin"), Path("/opt/homebrew/bin")):
    if _extra.is_dir() and str(_extra) not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + str(_extra)


def wait_until_healthy(base_url: str, timeout: float = 30.0, path: str = "/openapi.json") -> None:
    deadline = time.monotonic() + timeout
    last = "no response"
    while time.monotonic() < deadline:
        try:
            r = httpx.get(base_url + path, timeout=2)
            if r.status_code == 200:
                return
            last = f"HTTP {r.status_code}"
        except httpx.HTTPError as exc:
            last = type(exc).__name__
        time.sleep(0.3)
    raise SandboxError(f"API at {base_url} did not become healthy within {timeout:.0f}s ({last}).")


class DockerSandbox:
    """Builds app_dir (which must contain a Dockerfile) and runs it locked down."""

    def __init__(self, app_dir: Path, *, memory: str = "512m", cpus: str = "1", pids: int = 128):
        self.app_dir = Path(app_dir)
        self.memory, self.cpus, self.pids = memory, cpus, pids
        self.tag = f"emberforge-app:{uuid.uuid4().hex[:10]}"
        self.name = f"emberforge-{uuid.uuid4().hex[:10]}"
        self.base_url = ""

    @staticmethod
    def available() -> bool:
        if not shutil.which("docker"):
            return False
        return subprocess.run(["docker", "info"], capture_output=True).returncode == 0

    def run_args(self) -> list[str]:
        return [
            "docker", "run", "-d", "--rm", "--name", self.name,
            # Reachable only from this machine, on a random port.
            "-p", f"127.0.0.1::{CONTAINER_PORT}",
            "--memory", self.memory, "--cpus", self.cpus, "--pids-limit", str(self.pids),
            "--read-only", "--tmpfs", "/tmp:rw,size=64m",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", "10001:10001",
            self.tag,
        ]

    def start(self, timeout: float = 60.0) -> str:
        if not (self.app_dir / "Dockerfile").exists():
            raise SandboxError(f"No Dockerfile in {self.app_dir}")
        build = subprocess.run(["docker", "build", "-q", "-t", self.tag, str(self.app_dir)],
                               capture_output=True, text=True)
        if build.returncode != 0:
            raise SandboxError("docker build failed:\n" + build.stderr[-4000:])
        run = subprocess.run(self.run_args(), capture_output=True, text=True)
        if run.returncode != 0:
            raise SandboxError("docker run failed:\n" + run.stderr[-4000:])
        port = subprocess.run(["docker", "port", self.name, str(CONTAINER_PORT)],
                              capture_output=True, text=True).stdout.strip().splitlines()[0]
        self.base_url = "http://" + port.replace("0.0.0.0", "127.0.0.1")
        try:
            wait_until_healthy(self.base_url, timeout)
        except SandboxError as exc:
            raise SandboxError(f"{exc}\nContainer logs:\n{self.logs()}") from None
        return self.base_url

    def logs(self) -> str:
        r = subprocess.run(["docker", "logs", "--tail", "200", self.name], capture_output=True, text=True)
        return (r.stdout + r.stderr)[-8000:]

    def stop(self) -> None:
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)
        subprocess.run(["docker", "rmi", "-f", self.tag], capture_output=True)


class LocalSandbox:
    """Runs `uvicorn main:app` from app_dir as a local process. NOT isolated."""

    def __init__(self, app_dir: Path, *, module: str = "main:app"):
        self.app_dir = Path(app_dir)
        self.module = module
        self.proc: subprocess.Popen | None = None
        self.base_url = ""
        self._log = self.app_dir.parent / "local-sandbox.log"

    def start(self, timeout: float = 30.0) -> str:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        # Pass a minimal environment so the app never sees API keys or other secrets.
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}
        log = open(self._log, "w")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", self.module, "--host", "127.0.0.1", "--port", str(port)],
            cwd=self.app_dir, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        self.base_url = f"http://127.0.0.1:{port}"
        try:
            wait_until_healthy(self.base_url, timeout)
        except SandboxError as exc:
            self.stop()
            raise SandboxError(f"{exc}\nLogs:\n{self.logs()}") from None
        return self.base_url

    def logs(self) -> str:
        return self._log.read_text()[-8000:] if self._log.exists() else ""

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
