"""The only path to the model. Every call goes through the budget guard and is logged.

The Muse Ember endpoint is assumed to be OpenAI-compatible (POST {base}/chat/completions).
Adjust `_post` if the hackathon API differs.
"""
from __future__ import annotations

import json
from typing import Any, Callable, TypeVar

import httpx

from .config import Settings
from .exceptions import BudgetExceeded, ContractViolation, ModelNotConfigured
from .store import Store

T = TypeVar("T")
# A parser turns the model's JSON into a value, or lists what is wrong with it.
Parser = Callable[[Any], "tuple[T | None, list[str]]"]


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

    def ask_checked(self, *, run_id: str | None, stage: str, label: str, system: str, user: str,
                    parse: Parser, max_attempts: int = 2, max_tokens: int = 4096) -> T:
        """Ask for JSON, check it with `parse`, and retry with the problems listed.

        Makes at most `max_attempts` calls, then raises ContractViolation. Budget and
        configuration errors are not retried.
        """
        problems: list[str] = []
        for attempt in range(1, max_attempts + 1):
            prompt = user if attempt == 1 else (
                f"{user}\n\nYour previous answer was rejected. Fix every problem below and return "
                "the complete corrected JSON:\n" + "\n".join(f"- {p}" for p in problems))
            try:
                answer = self.chat_json(run_id=run_id, stage=f"{stage}-{attempt}", system=system,
                                        user=prompt, max_tokens=max_tokens)
            except ValueError as exc:  # includes json.JSONDecodeError
                value, problems = None, [f"the answer is not valid JSON: {exc}"]
            else:
                value, problems = parse(answer)
            if value is not None and not problems:
                return value
        raise ContractViolation(f"{label} gave up after {max_attempts} attempts:\n"
                                + "\n".join(f"- {p}" for p in problems))

    def _post(self, body: dict) -> dict:
        resp = self.client.post(
            f"{self.settings.api_base}/chat/completions",
            headers={"Authorization": f"Bearer {self.settings.api_key}"},
            json=body,
        )
        resp.raise_for_status()
        return resp.json()
