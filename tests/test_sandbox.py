from pathlib import Path

import pytest

from emberforge.exceptions import SandboxError
from emberforge.sandbox import DockerSandbox, LocalSandbox


def test_docker_run_is_locked_down():
    joined = " ".join(DockerSandbox(Path(".")).run_args())
    for flag in ["--read-only", "--cap-drop ALL", "no-new-privileges", "--pids-limit",
                 "--memory", "127.0.0.1::8000", "--user 10001:10001"]:
        assert flag in joined


def test_docker_needs_a_dockerfile(tmp_path):
    with pytest.raises(SandboxError):
        DockerSandbox(tmp_path).start()


def test_local_sandbox_reports_a_broken_app(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text("raise RuntimeError('boom')\n")
    with pytest.raises(SandboxError, match="boom"):
        LocalSandbox(app).start(timeout=10)
