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


def _error(running):
    e = SandboxError("not healthy")
    e.app_was_running = running
    return e


def test_unreachable_running_app_is_retried_once(monkeypatch):
    """Found by the benchmark: an app that was up but unreachable through the relay."""
    box, calls = DockerSandbox(Path(".")), []

    def flaky(timeout):
        calls.append(timeout)
        if len(calls) == 1:
            raise _error(running=True)
        return "http://127.0.0.1:1"
    monkeypatch.setattr(box, "_start_once", flaky)
    assert box.start() == "http://127.0.0.1:1" and len(calls) == 2


def test_crashed_app_is_not_retried(monkeypatch):
    box, calls = DockerSandbox(Path(".")), []
    monkeypatch.setattr(box, "_start_once", lambda t: calls.append(t) or (_ for _ in ()).throw(_error(False)))
    with pytest.raises(SandboxError):
        box.start()
    assert len(calls) == 1


def test_relay_target_is_configurable():
    assert DockerSandbox(Path(".")).relay_args("172.18.0.2")[-2] == "172.18.0.2"
