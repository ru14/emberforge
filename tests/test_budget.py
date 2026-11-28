import httpx
import pytest

from conftest import fake_model_client
from emberforge.exceptions import BudgetExceeded, ModelNotConfigured
from emberforge.gateway import Gateway
from emberforge.store import Store


def test_gateway_logs_cost(make_settings, tmp_path):
    store = Store(tmp_path)
    gw = Gateway(make_settings(), store, client=fake_model_client())
    assert gw.chat_json(run_id="r1", stage="t", system="s", user="u", max_tokens=500) == {"ok": True}
    assert store.run_cost("r1")["cost_usd"] == pytest.approx((1000 * 1 + 500 * 2) / 1e6)


def test_budget_guard_refuses_before_calling(make_settings, tmp_path):
    calls = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(500)))
    gw = Gateway(make_settings(budget_usd=0.001), Store(tmp_path), client=client)
    with pytest.raises(BudgetExceeded):
        gw.chat(run_id=None, stage="t", system="s", user="u", max_tokens=1_000_000)
    assert calls == []


def test_spending_accumulates_until_refused(make_settings, tmp_path):
    # Each call costs (1000*1 + 500*2)/1e6 = $0.002; the worst case reserved is about the same.
    store = Store(tmp_path)
    gw = Gateway(make_settings(budget_usd=0.005), store, client=fake_model_client())
    made = 0
    with pytest.raises(BudgetExceeded):
        for _ in range(10):
            gw.chat(run_id="r", stage="t", system="s", user="u", max_tokens=500)
            made += 1
    assert made == 2
    assert store.total_spent() <= 0.005


def test_unconfigured_model_is_refused(make_settings):
    gw = Gateway(make_settings(api_key=""), Store(make_settings().home))
    with pytest.raises(ModelNotConfigured):
        gw.chat(run_id=None, stage="t", system="s", user="u")
