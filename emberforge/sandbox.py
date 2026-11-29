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
APP_ALIAS = "app"
RELAY_SOURCE = (Path(__file__).parent / "templates" / "relay" / "relay.py").read_text()
RELAY_IMAGE = "python:3.11-slim"  # same base image as the app template, so no extra download
# Every container, network and image EmberForge creates carries the ID of the process that
# created it, so `emberforge cleanup` can tell leftovers of a crashed run from a live run.
OWNER_LABEL = "emberforge.pid"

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
    """Builds app_dir (which must contain a Dockerfile) and runs it locked down.

    Network layout, created fresh for every start and removed by stop():

        host 127.0.0.1:<random>  ->  relay container  ->  private network  ->  app container

    The private network is created with --internal, so it has no route out: the app cannot
    reach the internet, this machine or the local network. The relay is our own fixed
    script (templates/relay/relay.py) that forwards to the app's port and nothing else.
    """

    def __init__(self, app_dir: Path, *, memory: str = "512m", cpus: str = "1", pids: int = 128):
        self.app_dir = Path(app_dir)
        self.memory, self.cpus, self.pids = memory, cpus, pids
        run = uuid.uuid4().hex[:10]
        self.tag = f"emberforge-app:{run}"
        self.name = f"emberforge-{run}"
        self.relay_name = f"emberforge-relay-{run}"
        self.network = f"emberforge-net-{run}"
        self.base_url = ""
        self._owner = f"{OWNER_LABEL}={os.getpid()}"

    @staticmethod
    def available() -> bool:
        if not shutil.which("docker"):
            return False
        return subprocess.run(["docker", "info"], capture_output=True).returncode == 0

    def _lockdown(self, memory: str, cpus: str, pids: int) -> list[str]:
        return [
            "--memory", memory, "--cpus", cpus, "--pids-limit", str(pids),
            "--read-only", "--tmpfs", "/tmp:rw,size=64m",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", "10001:10001",
        ]

    def run_args(self) -> list[str]:
        """The app container: private network only, no published port."""
        return [
            "docker", "run", "-d", "--name", self.name, "--label", self._owner,
            "--network", self.network, "--network-alias", APP_ALIAS,
            *self._lockdown(self.memory, self.cpus, self.pids),
            self.tag,
        ]

    def relay_args(self, target: str = APP_ALIAS) -> list[str]:
        """The relay container: reachable only from this machine, on a random port.

        target: the app's address on the private network. start() passes its IP address, so the
        relay never depends on Docker's name lookup, which could lag after a network connect.
        """
        return [
            "docker", "run", "-d", "--name", self.relay_name, "--label", self._owner,
            "-p", f"127.0.0.1::{CONTAINER_PORT}",
            "-e", "PYTHONDONTWRITEBYTECODE=1",
            *self._lockdown("64m", "0.5", 32),
            RELAY_IMAGE,
            # The script is passed inline rather than mounted: macOS privacy rules can stop
            # Docker from reading files in folders such as Downloads or Documents.
            "python", "-c", RELAY_SOURCE, "0.0.0.0", str(CONTAINER_PORT), target, str(CONTAINER_PORT),
        ]

    def _docker(self, *args: str, what: str) -> str:
        r = subprocess.run(["docker", *args], capture_output=True, text=True)
        if r.returncode != 0:
            raise SandboxError(f"{what} failed:\n{r.stderr[-4000:]}")
        return r.stdout.strip()

    def start(self, timeout: float = 60.0, attempts: int = 2) -> str:
        """Build and start the app behind the relay; return its base URL.

        If the app is running but unreachable through the relay, the whole setup is torn down and
        started once more. An app that crashed is not retried: that is the app's fault.
        """
        for attempt in range(1, attempts + 1):
            try:
                return self._start_once(timeout)
            except SandboxError as exc:
                if attempt == attempts or not getattr(exc, "app_was_running", False):
                    raise

        raise AssertionError("unreachable")

    def _app_running(self) -> bool:
        r = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", self.name],
                           capture_output=True, text=True)
        return r.stdout.strip() == "true"

    def _start_once(self, timeout: float) -> str:
        if not (self.app_dir / "Dockerfile").exists():
            raise SandboxError(f"No Dockerfile in {self.app_dir}")
        try:
            self._docker("build", "-q", "--label", self._owner, "-t", self.tag, str(self.app_dir),
                         what="docker build")
            self._docker("network", "create", "--internal", "--label", self._owner, self.network,
                         what="creating the private network")
            self._docker(*self.run_args()[1:], what="starting the app container")
            ip = self._docker("inspect", "-f", "{{(index .NetworkSettings.Networks \"%s\").IPAddress}}" % self.network,
                              self.name, what="reading the app's address")
            self._docker(*self.relay_args(ip or APP_ALIAS)[1:], what="starting the relay")
            self._docker("network", "connect", self.network, self.relay_name, what="connecting the relay")
            port = self._docker("port", self.relay_name, str(CONTAINER_PORT), what="reading the relay port")
            self.base_url = "http://" + port.splitlines()[0].replace("0.0.0.0", "127.0.0.1")
            try:
                wait_until_healthy(self.base_url, timeout)
            except SandboxError as exc:
                error = SandboxError(f"{exc}\nContainer logs:\n{self.logs()}")
                error.app_was_running = self._app_running()
                raise error from None
        except BaseException:
            self.stop()  # never leave containers or networks behind
            raise
        return self.base_url

    def logs(self) -> str:
        r = subprocess.run(["docker", "logs", "--tail", "5000", self.name], capture_output=True, text=True)
        return (r.stdout + r.stderr)[-400_000:]

    def stop(self) -> None:
        """Remove both containers, the private network and the image; retry until gone."""
        for _ in range(5):
            subprocess.run(["docker", "rm", "-f", self.relay_name, self.name], capture_output=True)
            subprocess.run(["docker", "network", "rm", self.network], capture_output=True)
            if not self._leftovers():
                break
            time.sleep(0.5)
        subprocess.run(["docker", "rmi", "-f", self.tag], capture_output=True)

    def _leftovers(self) -> list[str]:
        containers = subprocess.run(
            ["docker", "ps", "-aq", "--filter", f"name=^({self.name}|{self.relay_name})$"],
            capture_output=True, text=True).stdout.split()
        networks = subprocess.run(
            ["docker", "network", "ls", "-q", "--filter", f"name=^{self.network}$"],
            capture_output=True, text=True).stdout.split()
        return containers + networks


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
        return self._log.read_text()[-400_000:] if self._log.exists() else ""

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
