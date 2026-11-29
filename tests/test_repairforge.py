import json

import pytest

from conftest import fake_model_client
from emberforge.exceptions import PatchRejected
from emberforge.gateway import Gateway
from emberforge.repairforge import repair
from emberforge.schemas import PatchFile, SuiteResult, TestResult
from emberforge.store import Store
from emberforge.validation.patch_validator import apply_patch, check_path

APP_V1 = "from fastapi import FastAPI\n\napp = FastAPI()\nVERSION = 1\n"
APP_V2 = "from fastapi import FastAPI\n\napp = FastAPI()\nVERSION = 2\n"

FAILING = SuiteResult(suite="visible-0", tests=[
    TestResult(id="unknown todo returns 404", kind="scenario", outcome="failed", message="got 500")])


@pytest.mark.parametrize("bad", ["../evil.py", "/etc/x.py", "tests/test_api.py", "test_x.py",
                                 "conftest.py", "Dockerfile", "requirements.txt", ""])
def test_guard_rejects(tmp_path, bad):
    with pytest.raises(PatchRejected):
        check_path(tmp_path, bad)


def test_patch_is_all_or_nothing(tmp_path):
    (tmp_path / "main.py").write_text(APP_V1)
    with pytest.raises(PatchRejected):
        apply_patch(tmp_path, [PatchFile(path="main.py", content=APP_V2),
                               PatchFile(path="../escape.py", content="")])
    assert (tmp_path / "main.py").read_text() == APP_V1
    diff = apply_patch(tmp_path, [PatchFile(path="main.py", content=APP_V2)])
    assert "-VERSION = 1" in diff and "+VERSION = 2" in diff


@pytest.mark.parametrize("content, expected", [
    ("import subprocess\nfrom fastapi import FastAPI\napp = FastAPI()\n", "'subprocess' is not allowed"),
    ("from fastapi import FastAPI\napp = FastAPI()\nopen('/etc/passwd')\n", r"open\(\) is not allowed"),
    ("from fastapi import FastAPI\napi = FastAPI()\n", "must create the app"),
    ("def broken(:\n", "syntax error"),
])
def test_patches_must_pass_the_code_checks(tmp_path, content, expected):
    (tmp_path / "main.py").write_text(APP_V1)
    with pytest.raises(PatchRejected, match=expected):
        apply_patch(tmp_path, [PatchFile(path="main.py", content=content)])
    assert (tmp_path / "main.py").read_text() == APP_V1


def test_helper_modules_need_no_app(tmp_path):
    (tmp_path / "main.py").write_text(APP_V1)
    apply_patch(tmp_path, [PatchFile(path="store.py", content="TODOS = {}\n")])
    assert (tmp_path / "store.py").exists()


def _repair_with(answer: str, make_settings, tmp_path):
    app = tmp_path / "app"
    app.mkdir(exist_ok=True)
    (app / "main.py").write_text(APP_V1)
    gw = Gateway(make_settings(), Store(tmp_path), client=fake_model_client(content=answer))
    return app, repair(gw, run_id="r", app_dir=app, requirements="", results=FAILING, round_no=1)


def test_repair_applies_a_valid_patch(make_settings, tmp_path):
    answer = json.dumps({"explanation": "fix", "files": [{"path": "main.py", "content": APP_V2}]})
    app, outcome = _repair_with(answer, make_settings, tmp_path)
    assert outcome.round == 1 and outcome.explanation == "fix"
    assert (app / "main.py").read_text() == APP_V2


@pytest.mark.parametrize("answer", [
    "not json at all",
    json.dumps({"explanation": "no files key"}),
    json.dumps({"files": [{"path": "main.py"}]}),  # missing content
    json.dumps({"files": [{"path": "tests/test_api.py", "content": ""}]}),
])
def test_repair_rejects_bad_answers(answer, make_settings, tmp_path):
    with pytest.raises(PatchRejected):
        _repair_with(answer, make_settings, tmp_path)
    assert (tmp_path / "app" / "main.py").read_text() == APP_V1


def test_server_errors_keeps_distinct_tracebacks():
    from emberforge.repairforge import server_errors
    tb = ('Traceback (most recent call last):\n  File "/app/main.py", line 34, in get_user\n'
          '    if credentials.token not in TOKENS:\n'
          "AttributeError: 'HTTPAuthorizationCredentials' object has no attribute 'token'\n")
    other = ('Traceback (most recent call last):\n  File "/app/main.py", line 9, in f\n'
             "KeyError: 5\n")
    log = "INFO: started\n" + tb * 20 + 'INFO: "GET /todos HTTP/1.1" 500\n' + other
    out = server_errors(log)
    assert out.count("AttributeError") == 1 and out.count("KeyError: 5") == 1
    assert "credentials.token" in out and "INFO" not in out
    assert server_errors("INFO: all fine\n") == ""


def test_repair_prompt_includes_server_errors(make_settings, tmp_path):
    sent = []
    import httpx
    def handler(request):
        sent.append(json.loads(request.content)["messages"][1]["content"])
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(
            {"files": [{"path": "main.py", "content": APP_V2}]})}}], "usage": {}})
    app = tmp_path / "app"
    app.mkdir()
    (app / "main.py").write_text(APP_V1)
    gw = Gateway(make_settings(), Store(tmp_path), client=httpx.Client(transport=httpx.MockTransport(handler)))
    log = "Traceback (most recent call last):\n  File \"x\", line 1\nValueError: boom\n"
    repair(gw, run_id="r", app_dir=app, requirements="", results=FAILING, round_no=1, server_log=log)
    assert "Errors in the server log" in sent[0] and "ValueError: boom" in sent[0]
