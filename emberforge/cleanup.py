"""Finds and removes Docker resources left behind by EmberForge runs that died mid-way.

DockerSandbox.stop() removes everything after a normal run or a failed start. This covers
the remaining case: the EmberForge process itself was killed (Ctrl-C, a crash, a reboot)
before stop() ran.

A resource counts as left over when the process that created it (its `emberforge.pid`
label) is no longer running. Resources from before labels existed have no owner and are
always treated as left over. Resources owned by a live process are never touched.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass

from .sandbox import OWNER_LABEL

CONTAINER_PREFIX = "emberforge-"
NETWORK_PREFIX = "emberforge-net-"
IMAGE_REPO = "emberforge-app"


@dataclass(frozen=True)
class Resource:
    kind: str  # "container", "network" or "image"
    name: str
    owner_pid: int | None

    @property
    def describe(self) -> str:
        owner = f"process {self.owner_pid}" if self.owner_pid else "no owner label"
        return f"{self.kind} {self.name} ({owner})"


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # exists, owned by someone else
        return True
    return True


def _lines(*args: str) -> list[list[str]]:
    r = subprocess.run(["docker", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"docker {' '.join(args[:2])} failed: {r.stderr.strip()[-500:]}")
    return [line.split("\t") for line in r.stdout.splitlines() if line.strip()]


def _pid(raw: str) -> int | None:
    raw = raw.strip()
    return int(raw) if raw.isdigit() else None


def list_resources() -> list[Resource]:
    """Every EmberForge container, network and image, with its owner if labelled."""
    found: list[Resource] = []
    fmt = "{{.Names}}\t{{.Label \"%s\"}}" % OWNER_LABEL
    for name, *rest in _lines("ps", "-a", "--filter", f"name=^{CONTAINER_PREFIX}", "--format", fmt):
        found.append(Resource("container", name, _pid(rest[0] if rest else "")))
    fmt = "{{.Name}}\t{{.Label \"%s\"}}" % OWNER_LABEL
    for name, *rest in _lines("network", "ls", "--filter", f"name=^{NETWORK_PREFIX}", "--format", fmt):
        found.append(Resource("network", name, _pid(rest[0] if rest else "")))
    for (ref,) in _lines("images", IMAGE_REPO, "--format", "{{.Repository}}:{{.Tag}}"):
        label = _lines("image", "inspect", "-f", '{{index .Config.Labels "%s"}}' % OWNER_LABEL, ref)
        found.append(Resource("image", ref, _pid(label[0][0] if label else "")))
    return found


def leftovers() -> list[Resource]:
    return [r for r in list_resources() if r.owner_pid is None or not pid_alive(r.owner_pid)]


def remove(resources: list[Resource]) -> list[str]:
    """Remove containers, then networks, then images. Returns error messages, if any."""
    errors = []
    order = {"container": 0, "network": 1, "image": 2}
    commands = {"container": ["rm", "-f"], "network": ["network", "rm"], "image": ["rmi", "-f"]}
    for r in sorted(resources, key=lambda r: order[r.kind]):
        result = subprocess.run(["docker", *commands[r.kind], r.name], capture_output=True, text=True)
        if result.returncode != 0:
            errors.append(f"could not remove {r.describe}: {result.stderr.strip()[-300:]}")
    return errors
