"""The only path to the model. Every call goes through the budget guard and is logged.

The Muse Ember endpoint is assumed to be OpenAI-compatible (POST {base}/chat/completions).
Adjust `_post` if the hackathon API differs.
"""
from __future__ import annotations

import json

import httpx

from .config import Settings
from .store import Store


class BudgetExceeded(RuntimeError):
    pass


class ModelNotConfigured(RuntimeError):
    pass


def estimate_tokens(text: str) -> int:
    # Rough and deliberately generous (about 3 characters per token).
    return len(text) // 3 + 1


class BudgetGuard:
    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        s = self.settings
        return (input_tokens * s.price_in_per_mtok + output_tokens * s.price_out_per_mtok) / 1_000_000

    def remaining(self) -> float:
        return self.settings.budget_usd - self.store.total_spent()

    def check(self, prompt_tokens: int, max_output_tokens: int) -> None:
        """Refuse the call if its worst case could take spending past the cap."""
        worst_case = self.cost(prompt_tokens, max_output_tokens)
        if worst_case > self.remaining():
            raise BudgetExceeded(
                f"Call could cost up to ${worst_case:.4f}; only ${self.remaining():.4f} of "
                f"${self.settings.budget_usd:.2f} left."
            )


class Gateway:
    def __init__(self, settings: Settings, store: Store, client: httpx.Client | None = None):
        self.settings = settings
        self.store = store
        self.guard = BudgetGuard(settings, store)
        self.client = client or httpx.Client(timeout=120)

    def chat(self, *, run_id: str | None, stage: str, system: str, user: str,
             max_tokens: int = 2048, json_mode: bool = False) -> str:
        if not self.settings.model_configured:
            raise ModelNotConfigured("Set EMBER_API_BASE, EMBER_API_KEY and EMBER_MODEL (see .env.example).")
        self.guard.check(estimate_tokens(system + user), max_tokens)

        body: dict = {
            "model": self.settings.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": 0,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        data = self._post(body)

        usage = data.get("usage") or {}
        tin = int(usage.get("prompt_tokens") or estimate_tokens(system + user))
        content = data["choices"][0]["message"]["content"] or ""
        tout = int(usage.get("completion_tokens") or estimate_tokens(content))
        self.store.record_call(run_id, stage, tin, tout, self.guard.cost(tin, tout))
        return content

    def chat_json(self, **kwargs) -> dict:
        text = self.chat(json_mode=True, **kwargs).strip()
        if text.startswith("```"):
            text = text.strip("`").split("\n", 1)[1].rsplit("```", 1)[0]
        return json.loads(text)

    def _post(self, body: dict) -> dict:
        resp = self.client.post(
            f"{self.settings.api_base}/chat/completions",
            headers={"Authorization": f"Bearer {self.settings.api_key}"},
            json=body,
        )
        resp.raise_for_status()
        return resp.json()
