from pathlib import Path

import httpx
import pytest

from emberforge.config import Settings
from emberforge.gateway import BudgetExceeded, Gateway
from emberforge.repairforge import PatchRejected, apply_patch, check_path
from emberforge.sandbox import DockerSandbox
from emberforge.store import Store
from emberforge.testforge import scenarios as sc


def settings(tmp_path, budget=10.0, **kw):
    base = dict(api_base="https://model.test/v1", api_key="k", model="m",
                price_in_per_mtok=1.0, price_out_per_mtok=2.0, budget_usd=budget, home=tmp_path)
    return Settings(**{**base, **kw})


# visible / hidden split --------------------------------------------------------
def test_split_is_stable_and_overridable():
    s = [{"name": f"s{i}", "steps": [{}]} for i in range(50)]
    v1, h1 = sc.split(s)
    v2, h2 = sc.split(list(reversed(s)))
    assert {x["name"] for x in h1} == {x["name"] for x in h2}
    assert 5 <= len(h1) <= 25
    assert sc.is_hidden({"name": "s0", "hidden": True})
    assert not sc.is_hidden({"name": "s0", "hidden": False})


def test_subset_mismatch():
    assert sc._subset_mismatch({"a": 1}, {"a": 1, "b": 2}) is None
    assert "missing" in sc._subset_mismatch({"c": 1}, {"a": 1})
    assert "expected 1" in sc._subset_mismatch({"a": 1}, {"a": 2})


# repair guard ---------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["../evil.py", "/etc/x.py", "tests/test_api.py", "test_x.py",
                                 "conftest.py", "Dockerfile", "requirements.txt", ""])
def test_guard_rejects(tmp_path, bad):
    with pytest.raises(PatchRejected):
        check_path(tmp_path, bad)


def test_patch_is_all_or_nothing(tmp_path):
    (tmp_path / "main.py").write_text("x = 1\n")
    with pytest.raises(PatchRejected):
        apply_patch(tmp_path, [{"path": "main.py", "content": "x = 2\n"},
                               {"path": "../escape.py", "content": ""}])
    assert (tmp_path / "main.py").read_text() == "x = 1\n"
    diff = apply_patch(tmp_path, [{"path": "main.py", "content": "x = 2\n"}])
    assert "-x = 1" in diff and "+x = 2" in diff


# budget guard ---------------------------------------------------------------------
def _fake_model(content='{"ok": true}', tin=1000, tout=500):
    def handler(request):
        return httpx.Response(200, json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": tin, "completion_tokens": tout}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_gateway_logs_cost(tmp_path):
    s = settings(tmp_path)
    store = Store(tmp_path)
    gw = Gateway(s, store, client=_fake_model())
    assert gw.chat_json(run_id="r1", stage="t", system="s", user="u", max_tokens=500) == {"ok": True}
    assert store.run_cost("r1")["cost_usd"] == pytest.approx((1000 * 1 + 500 * 2) / 1e6)


def test_budget_guard_refuses_before_calling(tmp_path):
    calls = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(500)))
    gw = Gateway(settings(tmp_path, budget=0.001), Store(tmp_path), client=client)
    with pytest.raises(BudgetExceeded):
        gw.chat(run_id=None, stage="t", system="s", user="u", max_tokens=1_000_000)
    assert calls == []


# sandbox --------------------------------------------------------------------------
def test_docker_run_is_locked_down():
    args = DockerSandbox(Path(".")).run_args()
    joined = " ".join(args)
    for flag in ["--read-only", "--cap-drop ALL", "no-new-privileges", "--pids-limit",
                 "--memory", "127.0.0.1::8000", "--user 10001:10001"]:
        assert flag in joined
