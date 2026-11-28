import httpx
import pytest

from emberforge.config import Settings


@pytest.fixture
def make_settings(tmp_path):
    def make(**overrides) -> Settings:
        base = dict(api_base="https://model.test/v1", api_key="k", model="m",
                    price_in_per_mtok=1.0, price_out_per_mtok=2.0, budget_usd=10.0, home=tmp_path)
        return Settings(**{**base, **overrides})
    return make


def fake_model_client(content='{"ok": true}', tin=1000, tout=500) -> httpx.Client:
    """An httpx client that answers like an OpenAI-compatible chat endpoint."""
    def handler(request):
        return httpx.Response(200, json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": tin, "completion_tokens": tout}})
    return httpx.Client(transport=httpx.MockTransport(handler))
