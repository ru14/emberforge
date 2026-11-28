import json

import pytest

from conftest import fake_model_client
from emberforge.exceptions import PatchRejected
from emberforge.gateway import Gateway
from emberforge.repairforge import repair
from emberforge.schemas import PatchFile, SuiteResult, TestResult
from emberforge.store import Store
from emberforge.validation.patch_validator import apply_patch, check_path

FAILING = SuiteResult(suite="visible-0", tests=[
    TestResult(id="unknown todo returns 404", kind="scenario", outcome="failed", message="got 500")])


@pytest.mark.parametrize("bad", ["../evil.py", "/etc/x.py", "tests/test_api.py", "test_x.py",
                                 "conftest.py", "Dockerfile", "requirements.txt", ""])
def test_guard_rejects(tmp_path, bad):
    with pytest.raises(PatchRejected):
        check_path(tmp_path, bad)


def test_patch_is_all_or_nothing(tmp_path):
    (tmp_path / "main.py").write_text("x = 1\n")
    with pytest.raises(PatchRejected):
        apply_patch(tmp_path, [PatchFile(path="main.py", content="x = 2\n"),
                               PatchFile(path="../escape.py", content="")])
    assert (tmp_path / "main.py").read_text() == "x = 1\n"
    diff = apply_patch(tmp_path, [PatchFile(path="main.py", content="x = 2\n")])
    assert "-x = 1" in diff and "+x = 2" in diff


def _repair_with(answer: str, make_settings, tmp_path):
    app = tmp_path / "app"
    app.mkdir(exist_ok=True)
    (app / "main.py").write_text("x = 1\n")
    gw = Gateway(make_settings(), Store(tmp_path), client=fake_model_client(content=answer))
    return app, repair(gw, run_id="r", app_dir=app, requirements="", results=FAILING, round_no=1)


def test_repair_applies_a_valid_patch(make_settings, tmp_path):
    answer = json.dumps({"explanation": "fix", "files": [{"path": "main.py", "content": "x = 2\n"}]})
    app, outcome = _repair_with(answer, make_settings, tmp_path)
    assert outcome.round == 1 and outcome.explanation == "fix"
    assert (app / "main.py").read_text() == "x = 2\n"


@pytest.mark.parametrize("answer", [
    "not json at all",
    json.dumps({"explanation": "no files key"}),
    json.dumps({"files": [{"path": "main.py"}]}),  # missing content
    json.dumps({"files": [{"path": "tests/test_api.py", "content": ""}]}),
])
def test_repair_rejects_bad_answers(answer, make_settings, tmp_path):
    with pytest.raises(PatchRejected):
        _repair_with(answer, make_settings, tmp_path)
    assert (tmp_path / "app" / "main.py").read_text() == "x = 1\n"
