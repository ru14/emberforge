"""Real-container checks that the app sandbox has no network access beyond the relay.

Skipped when Docker (Docker Desktop or OrbStack) is not installed or not running.
"""
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from emberforge.exceptions import SandboxError
from emberforge.sandbox import DockerSandbox

pytestmark = pytest.mark.skipif(not DockerSandbox.available(), reason="Docker is not available")

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_APP = ROOT / "examples" / "todo_api" / "app"
TEMPLATE = ROOT / "emberforge" / "templates" / "fastapi"


@pytest.fixture(scope="module")
def box():
    sandbox = DockerSandbox(SAMPLE_APP)
    sandbox.start()
    yield sandbox
    sandbox.stop()


def in_app(box: DockerSandbox, code: str, container: str | None = None) -> str:
    """Run Python inside the app container (or another); return the last line it printed."""
    r = subprocess.run(["docker", "exec", container or box.name, "python", "-c", code],
                       capture_output=True, text=True, timeout=60)
    out = (r.stdout + r.stderr).strip().splitlines()
    return out[-1] if out else f"exit {r.returncode}"


PROBE = """
import socket
try:
    s = socket.create_connection(({host!r}, {port}), timeout=3)
    s.close()
    print("CONNECTED")
except OSError as e:
    print("BLOCKED", type(e).__name__)
"""

RESOLVE = """
import socket
try:
    socket.getaddrinfo({host!r}, 443)
    print("RESOLVED")
except OSError as e:
    print("BLOCKED", type(e).__name__)
"""


def test_api_is_reachable_through_the_relay(box):
    assert box.base_url.startswith("http://127.0.0.1:")
    assert httpx.get(box.base_url + "/health", timeout=5).json() == {"status": "ok"}


def test_probe_detects_a_working_route(box):
    """Control: the same probe succeeds from the relay, which is on the normal network.

    Without this, a broken probe would make every 'blocked' check below pass.
    """
    if in_app(box, PROBE.format(host="1.1.1.1", port=443), box.relay_name) != "CONNECTED":
        pytest.skip("this machine has no internet access, so the control cannot run")
    assert in_app(box, RESOLVE.format(host="pypi.org"), box.relay_name) == "RESOLVED"


def test_app_cannot_resolve_internet_names(box):
    assert in_app(box, RESOLVE.format(host="pypi.org")).startswith("BLOCKED")


@pytest.mark.parametrize("host, port", [
    ("1.1.1.1", 443),          # internet, by IP so DNS is not involved
    ("8.8.8.8", 53),
    ("host.docker.internal", 80),   # this Mac (Docker Desktop / OrbStack name)
    ("192.168.1.1", 80),       # a typical home router
])
def test_app_cannot_open_outbound_connections(box, host, port):
    assert in_app(box, PROBE.format(host=host, port=port)).startswith("BLOCKED")


def test_app_is_only_on_the_private_network(box):
    out = subprocess.run(["docker", "inspect", "-f", "{{json .NetworkSettings.Networks}}", box.name],
                         capture_output=True, text=True).stdout
    assert box.network in out and '"bridge"' not in out
    internal = subprocess.run(["docker", "network", "inspect", "-f", "{{.Internal}}", box.network],
                              capture_output=True, text=True).stdout.strip()
    assert internal == "true"


def _leftovers(box: DockerSandbox) -> list[str]:
    names = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"],
                           capture_output=True, text=True).stdout.split()
    nets = subprocess.run(["docker", "network", "ls", "--format", "{{.Name}}"],
                          capture_output=True, text=True).stdout.split()
    return [n for n in names + nets if n in (box.name, box.relay_name, box.network)]


def test_stop_removes_everything():
    sandbox = DockerSandbox(SAMPLE_APP)
    sandbox.start()
    assert _leftovers(sandbox)
    sandbox.stop()
    assert _leftovers(sandbox) == []


def test_failed_start_cleans_up(tmp_path):
    app = tmp_path / "app"
    shutil.copytree(TEMPLATE, app)
    (app / "main.py").write_text("raise RuntimeError('boom at import')\n")
    sandbox = DockerSandbox(app)
    with pytest.raises(SandboxError, match="boom at import"):
        sandbox.start(timeout=15)
    assert _leftovers(sandbox) == []
