import json
from pathlib import Path

import pytest

from emberforge.codeforge import TEMPLATE, generate_code, needs_auth, write_app
from emberforge.exceptions import ContractViolation
from emberforge.schemas import SpecBundle
from emberforge.validation.code_validator import check_code
from test_specforge import GOOD_CRITERIA, GOOD_SPEC, scripted_gateway

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = (ROOT / "examples" / "todo_api" / "app" / "main.py").read_text()
BUNDLE = SpecBundle(openapi=GOOD_SPEC, criteria=GOOD_CRITERIA)
GOOD_APP = (
    "from fastapi import FastAPI\n"
    "from pydantic import BaseModel, StrictBool\n\n"
    "TOKENS = {'test-token-alice': 'alice', 'test-token-bob': 'bob'}\n"
    "app = FastAPI(title='Todo API', version='1.0.0')\n"
)


# static checks ------------------------------------------------------------------------
def test_sample_app_passes():
    assert check_code(SAMPLE, require_test_tokens=True) == []


@pytest.mark.parametrize("snippet, expected", [
    ("import os", "'os' is not allowed"),
    ("import subprocess", "'subprocess' is not allowed"),
    ("from socket import socket", "'socket' is not allowed"),
    ("import requests", "'requests' is not allowed"),
    ("import os.path", "'os.path' is not allowed"),
    ("eval('1')", "eval() is not allowed"),
    ("exec('x=1')", "exec() is not allowed"),
    ("__import__('os')", "__import__() is not allowed"),
    ("getattr(app, '__globals__')", "getattr() is not allowed"),
    ("x = open('f')", "open() is not allowed"),
    ("y = ().__class__.__bases__", ".__bases__ is not allowed"),
    ("z = __builtins__", "__builtins__ is not allowed"),
])
def test_forbidden_code_is_rejected(snippet, expected):
    problems = check_code(GOOD_APP + snippet + "\n")
    assert any(expected in p for p in problems), problems


@pytest.mark.parametrize("source, expected", [
    ("from fastapi import FastAPI\napi = FastAPI()\n", "must create the app"),
    ("from fastapi import FastAPI\ndef make():\n    app = FastAPI()\n", "must create the app"),
    ("app = 5\n", "must create the app"),
    ("def broken(:\n", "syntax error"),
])
def test_app_must_exist_and_parse(source, expected):
    assert any(expected in p for p in check_code(source)), check_code(source)


def test_allowed_code_passes():
    ok = GOOD_APP + ("import fastapi.security\nfrom datetime import datetime\nimport threading\n"
                     "from typing import Annotated\napp2: FastAPI = FastAPI()\n")
    assert check_code(ok) == []
    assert check_code("import fastapi\napp: fastapi.FastAPI = fastapi.FastAPI()\n") == []


def test_test_tokens_are_required_when_asked():
    problems = check_code("from fastapi import FastAPI\napp = FastAPI()\n", require_test_tokens=True)
    assert len(problems) == 1 and "test-token-<name>" in problems[0]
    ok = "from fastapi import FastAPI\napp = FastAPI()\nPREFIX = 'test-token-'\n"
    assert check_code(ok, require_test_tokens=True) == []


# generation with a stand-in model ------------------------------------------------------
def test_good_code_first_time(make_settings, tmp_path):
    gw, sent, store = scripted_gateway(make_settings, tmp_path, [json.dumps({"main_py": GOOD_APP, "notes": "n"})])
    code = generate_code(gw, run_id="r", bundle=BUNDLE)
    assert code.main_py == GOOD_APP and len(sent) == 1
    assert '"openapi": "3.1.0"' in sent[0] and "AC-2: An unknown todo returns 404" in sent[0]
    assert "scenario" not in sent[0].lower()  # CodeForge never sees the tests


def test_forbidden_code_is_retried_with_the_problems(make_settings, tmp_path):
    bad = json.dumps({"main_py": "import subprocess\n" + GOOD_APP})
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [bad, json.dumps({"main_py": GOOD_APP})])
    generate_code(gw, run_id="r", bundle=BUNDLE)
    assert len(sent) == 2 and "'subprocess' is not allowed" in sent[1]


def test_missing_test_tokens_are_caught_when_the_spec_needs_auth(make_settings, tmp_path):
    no_tokens = json.dumps({"main_py": "from fastapi import FastAPI\napp = FastAPI()\n"})
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [no_tokens, no_tokens])
    with pytest.raises(ContractViolation, match="CodeForge gave up after 2 attempts"):
        generate_code(gw, run_id="r", bundle=BUNDLE)
    assert needs_auth(GOOD_SPEC)


@pytest.mark.parametrize("first", ["not json", json.dumps({"code": GOOD_APP})])
def test_malformed_answers_are_retried(first, make_settings, tmp_path):
    gw, sent, _ = scripted_gateway(make_settings, tmp_path, [first, json.dumps({"main_py": GOOD_APP})])
    generate_code(gw, run_id="r", bundle=BUNDLE)
    assert len(sent) == 2


def test_write_app_uses_the_fixed_template(tmp_path):
    from emberforge.codeforge import CodeAnswer
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "stale.py").write_text("old")
    app_dir = write_app(tmp_path, CodeAnswer(main_py=GOOD_APP, notes="Used strict types."))
    assert (app_dir / "main.py").read_text() == GOOD_APP
    for name in ("Dockerfile", "requirements.txt"):
        assert (app_dir / name).read_text() == (TEMPLATE / name).read_text()
    assert not (app_dir / "stale.py").exists()
    assert (tmp_path / "code-notes.md").read_text() == "Used strict types.\n"


def test_prompt_matches_the_checks():
    prompt = (ROOT / "emberforge" / "prompts" / "code.md").read_text()
    for needle in ["main_py", "app = FastAPI", "test-token-<name>", "test-token-s12-bob", "StrictBool",
                   "exclude_unset", "HTTPBearer(auto_error=False)", "no eval, exec, compile, open"]:
        assert needle in prompt


def test_getattr_with_a_plain_name_is_allowed():
    """Found by the benchmark: RepairForge's getattr(obj, "x", None) was rejected and ended repair."""
    ok = GOOD_APP + "x = getattr(app, 'title', None)\nsetattr(app, 'debug', False)\n"
    assert check_code(ok) == []
    for bad in ("getattr(app, '__class__')", "getattr(app, '__globals__')", "setattr(app, '__dict__', 1)"):
        assert any("getattr() is not allowed" in p or "setattr() is not allowed" in p
                   for p in check_code(GOOD_APP + f"y = {bad}\n")), bad


def test_ordinary_pydantic_idioms_are_allowed():
    """Found by the benchmark: getattr(self, field) and self.__dict__ in a repair were rejected."""
    ok = GOOD_APP + ("class M:\n    def f(self, k):\n        return getattr(self, k), self.__dict__.get(k)\n")
    assert check_code(ok) == []
    assert any(".__subclasses__ is not allowed" in p for p in check_code(GOOD_APP + "x = object.__subclasses__()\n"))
