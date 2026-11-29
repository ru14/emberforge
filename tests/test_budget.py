import json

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


# Meta Model API specifics -------------------------------------------------------------
REAL = dict(price_in_per_mtok=0.10, price_out_per_mtok=0.50, price_cached_per_mtok=0.004)


def test_cached_tokens_are_billed_at_the_cached_rate(make_settings, tmp_path):
    guard = Gateway(make_settings(**REAL), Store(tmp_path)).guard
    # 150K input (under the long-context threshold) of which 120K cached, 10K output.
    assert guard.cost(150_000, 10_000, cached_tokens=120_000) == pytest.approx(
        (30_000 * 0.10 + 120_000 * 0.004 + 10_000 * 0.50) / 1e6)


def test_long_context_bills_every_token_at_the_higher_rate(make_settings, tmp_path):
    guard = Gateway(make_settings(**REAL), Store(tmp_path)).guard
    assert guard.cost(200_000, 1000) == pytest.approx((200_000 * 0.10 + 1000 * 0.50) / 1e6)
    assert guard.cost(200_001, 1000) == pytest.approx(3 * (200_001 * 0.10 + 1000 * 0.50) / 1e6)


def _recording_client(responses):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return responses[min(len(sent) - 1, len(responses) - 1)]
    return httpx.Client(transport=httpx.MockTransport(handler)), sent


def _ok(content='{"ok": true}', cached=0, reasoning=0):
    return httpx.Response(200, json={
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 500,
                  "prompt_tokens_details": {"cached_tokens": cached},
                  "completion_tokens_details": {"reasoning_tokens": reasoning}}})


def test_request_body_and_usage_details(make_settings, tmp_path):
    client, sent = _recording_client([_ok(cached=800, reasoning=300)])
    store = Store(tmp_path)
    gw = Gateway(make_settings(**REAL, reasoning_effort="low"), store, client=client)
    gw.chat_json(run_id="r", stage="repair-2", system="s", user="u", max_tokens=700)
    body = sent[0]
    assert body["model"] == "m" and body["max_tokens"] == 700 and body["reasoning_effort"] == "low"
    assert body["prompt_cache_key"] == "emberforge-repair"
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][0] == {"role": "system", "content": "s"}  # stable prefix first
    row = store.db.execute("SELECT cached_tokens, reasoning_tokens, cost_usd FROM model_calls").fetchone()
    assert row[0] == 800 and row[1] == 300
    assert row[2] == pytest.approx((200 * 0.10 + 800 * 0.004 + 500 * 0.50) / 1e6)


def test_optional_parameters_can_be_switched_off(make_settings, tmp_path):
    client, sent = _recording_client([_ok()])
    gw = Gateway(make_settings(reasoning_effort="", json_mode="none"), Store(tmp_path), client=client)
    gw.chat_json(run_id="r", stage="spec-1", system="s", user="u")
    assert "reasoning_effort" not in sent[0] and "response_format" not in sent[0]


def test_rate_limits_are_retried_with_backoff(make_settings, tmp_path):
    waits = []
    client, sent = _recording_client([httpx.Response(429, headers={"retry-after": "7"}),
                                      httpx.Response(503), _ok()])
    gw = Gateway(make_settings(), Store(tmp_path), client=client, sleep=waits.append)
    assert gw.chat_json(run_id="r", stage="t", system="s", user="u") == {"ok": True}
    assert len(sent) == 3 and waits[0] >= 7 and len(waits) == 2


def test_persistent_errors_are_raised_and_not_billed(make_settings, tmp_path):
    client, sent = _recording_client([httpx.Response(429)])
    store = Store(tmp_path)
    gw = Gateway(make_settings(), store, client=client, sleep=lambda s: None)
    with pytest.raises(httpx.HTTPStatusError, match="429"):
        gw.chat(run_id="r", stage="t", system="s", user="u")
    assert len(sent) == 5 and store.run_cost("r")["calls"] == 0
    client, _ = _recording_client([httpx.Response(401, text="bad key")])
    with pytest.raises(httpx.HTTPStatusError, match="401"):
        Gateway(make_settings(), store, client=client).chat(run_id="r", stage="t", system="s", user="u")


def test_settings_read_dotenv_and_meta_key_name(tmp_path, monkeypatch):
    from emberforge.config import Settings
    for var in ("EMBER_API_KEY", "MODEL_API_KEY", "EMBER_MODEL", "EMBER_API_BASE",
                "EMBER_PRICE_IN_PER_MTOK", "EMBERFORGE_BUDGET_USD"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("# comment\nMODEL_API_KEY='from-dotenv'\nEMBER_PRICE_IN_PER_MTOK=0.10\n")
    s = Settings.from_env()
    assert s.api_key == "from-dotenv" and s.model == "muse-ember-1.0"
    assert s.api_base == "https://api.meta.ai/v1" and s.price_in_per_mtok == 0.10 and s.budget_usd == 8.0
    monkeypatch.setenv("EMBER_API_KEY", "from-env")  # real environment wins over .env
    assert Settings.from_env().api_key == "from-env"
