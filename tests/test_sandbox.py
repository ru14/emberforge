from pathlib import Path

import pytest

from emberforge.exceptions import SandboxError
from emberforge.sandbox import DockerSandbox, LocalSandbox


LOCKDOWN = ["--read-only", "--cap-drop ALL", "no-new-privileges", "--pids-limit", "--memory",
            "--user 10001:10001"]


def test_app_container_is_locked_down_and_private():
    box = DockerSandbox(Path("."))
    args = box.run_args()
    joined = " ".join(args)
    for flag in LOCKDOWN:
        assert flag in joined
    assert f"--network {box.network}" in joined
    assert "-p" not in args and "--publish" not in args  # only the relay publishes a port


def test_relay_is_locked_down_and_local_only():
    box = DockerSandbox(Path("."))
    joined = " ".join(box.relay_args())
    for flag in LOCKDOWN:
        assert flag in joined
    assert "-p 127.0.0.1::8000" in joined
    args = box.relay_args()
    assert args[args.index("-c") + 1].startswith('"""TCP relay')  # our fixed script, passed inline
    assert args[-4:] == ["0.0.0.0", "8000", "app", "8000"]


def test_docker_needs_a_dockerfile(tmp_path):
    with pytest.raises(SandboxError):
        DockerSandbox(tmp_path).start()


def test_local_sandbox_reports_a_broken_app(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text("raise RuntimeError('boom')\n")
    with pytest.raises(SandboxError, match="boom"):
        LocalSandbox(app).start(timeout=10)
