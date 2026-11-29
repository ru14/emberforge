"""`emberforge cleanup` against real Docker resources. Skipped without Docker."""
import os
import signal
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from emberforge import cleanup
from emberforge.cli import main
from emberforge.sandbox import OWNER_LABEL, RELAY_IMAGE, DockerSandbox

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_APP = ROOT / "examples" / "todo_api" / "app"

docker_only = pytest.mark.skipif(not DockerSandbox.available(), reason="Docker is not available")


def dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def names(resources) -> set[str]:
    return {r.name for r in resources}


def test_pid_alive():
    assert cleanup.pid_alive(os.getpid())
    assert not cleanup.pid_alive(dead_pid())


def test_sandbox_labels_everything_it_creates():
    box = DockerSandbox(Path("."))
    label = f"{OWNER_LABEL}={os.getpid()}"
    for args in (box.run_args(), box.relay_args()):
        assert args[args.index("--label") + 1] == label


@docker_only
def test_crashed_run_is_cleaned_up():
    """Kill a process mid-run with SIGKILL, so stop() never runs, then clean up after it."""
    script = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from emberforge.sandbox import DockerSandbox\n"
        f"box = DockerSandbox(Path({str(SAMPLE_APP)!r}))\n"
        "box.start()\n"
        "print(box.name, box.relay_name, box.network, box.tag, flush=True)\n"
        "time.sleep(600)\n"
    )
    proc = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
    try:
        created = set(proc.stdout.readline().split())
        assert len(created) == 4, "sandbox did not start"
    finally:
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait()

    found = names(cleanup.leftovers())
    assert created <= found, f"missing leftovers: {created - found}"
    assert cleanup.remove([r for r in cleanup.leftovers() if r.name in created]) == []
    assert not created & names(cleanup.list_resources())


@docker_only
def test_live_and_unlabelled_resources():
    tag = uuid.uuid4().hex[:8]
    live = f"emberforge-cleanuptest-live-{tag}"
    dead = f"emberforge-cleanuptest-dead-{tag}"
    legacy_net = f"emberforge-net-cleanuptest-legacy-{tag}"
    image = f"emberforge-app:cleanuptest-{tag}"
    sleeper = ["python", "-c", "import time; time.sleep(300)"]
    try:
        subprocess.run(["docker", "run", "-d", "--name", live, "--label", f"{OWNER_LABEL}={os.getpid()}",
                        RELAY_IMAGE, *sleeper], check=True, capture_output=True)
        subprocess.run(["docker", "run", "-d", "--name", dead, "--label", f"{OWNER_LABEL}={dead_pid()}",
                        RELAY_IMAGE, *sleeper], check=True, capture_output=True)
        subprocess.run(["docker", "network", "create", legacy_net], check=True, capture_output=True)
        subprocess.run(["docker", "tag", RELAY_IMAGE, image], check=True, capture_output=True)

        found = names(cleanup.leftovers())
        assert dead in found and legacy_net in found and image in found
        assert live not in found  # owned by this, still-running, test process

        assert main(["cleanup", "--dry-run"]) == 0
        assert {dead, legacy_net, image} <= names(cleanup.list_resources())  # dry run removed nothing

        mine = [r for r in cleanup.leftovers() if r.name in (dead, legacy_net, image)]
        assert cleanup.remove(mine) == []
        remaining = names(cleanup.list_resources())
        assert live in remaining and not {dead, legacy_net, image} & remaining
        # Untagging our test name must not delete the shared base image.
        assert subprocess.run(["docker", "image", "inspect", RELAY_IMAGE], capture_output=True).returncode == 0
    finally:
        subprocess.run(["docker", "rm", "-f", live, dead], capture_output=True)
        subprocess.run(["docker", "network", "rm", legacy_net], capture_output=True)
        subprocess.run(["docker", "rmi", image], capture_output=True)
