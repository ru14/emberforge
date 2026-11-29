"""The only path to the model. Every call goes through the budget guard and is logged.

Uses the Meta Model API's OpenAI-compatible Chat Completions endpoint
(POST https://api.meta.ai/v1/chat/completions; see dev.meta.ai/docs/quickstart).
"""
from __future__ import annotations

import json
import random
import time
from typing import Any, Callable, TypeVar

import httpx

from .config import LONG_CONTEXT_MULTIPLIER, LONG_CONTEXT_TOKENS, Settings
from .exceptions import BudgetExceeded, ContractViolation, ModelNotConfigured
from .store import Store
from . import trace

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

    def cost(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> float:
        """Cost in USD. cached_tokens are part of input_tokens, billed at the cached rate.

        A request over the long-context threshold is billed at the higher rate for all tokens.
        """
        s = self.settings
        cached_price = s.price_in_per_mtok if s.price_cached_per_mtok is None else s.price_cached_per_mtok
        cached = min(cached_tokens, input_tokens)
        usd = ((input_tokens - cached) * s.price_in_per_mtok + cached * cached_price
               + output_tokens * s.price_out_per_mtok) / 1_000_000
        return usd * LONG_CONTEXT_MULTIPLIER if input_tokens > LONG_CONTEXT_TOKENS else usd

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


RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRIES = 4


class Gateway:
    def __init__(self, settings: Settings, store: Store, client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.settings = settings
        self.store = store
        self.guard = BudgetGuard(settings, store)
        self.client = client or httpx.Client(timeout=300)
        self._sleep = sleep

    def chat(self, *, run_id: str | None, stage: str, system: str, user: str,
             max_tokens: int = 2048, json_mode: bool = False, attachments: list | None = None) -> str:
        """attachments: objects with .part (a Chat Completions content part), .tokens_estimate and
        .label, e.g. reader.Attachment for images and PDFs. Their bytes never go into the trace."""
        if not self.settings.model_configured:
            raise ModelNotConfigured("Set EMBER_API_KEY in .env (see .env.example).")
        attachments = attachments or []
        self.guard.check(estimate_tokens(system + user) + sum(a.tokens_estimate for a in attachments),
                         max_tokens)

        body: dict = {
            "model": self.settings.model,
            # System prompt first: the API caches matching prompt prefixes automatically.
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user if not attachments else
                          [{"type": "text", "text": user}, *[a.part for a in attachments]]}],
            "max_tokens": max_tokens,
            "temperature": 0,
            # A stable key per stage helps requests with the same instructions share a cache.
            "prompt_cache_key": f"emberforge-{stage.rsplit('-', 1)[0]}",
        }
        if self.settings.reasoning_effort:
            body["reasoning_effort"] = self.settings.reasoning_effort
        if json_mode and self.settings.json_mode == "json_object":
            body["response_format"] = {"type": "json_object"}
        data = self._post(body)

        usage = data.get("usage") or {}
        tin = int(usage.get("prompt_tokens") or estimate_tokens(system + user))
        content = data["choices"][0]["message"]["content"] or ""
        tout = int(usage.get("completion_tokens") or estimate_tokens(content))
        cached = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        reasoning = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        cost = self.guard.cost(tin, tout, cached)
        self.store.record_call(run_id, stage, tin, tout, cost,
                               cached_tokens=cached, reasoning_tokens=reasoning)
        trace.record(self.store, run_id, {
            "stage": stage, "model": self.settings.model, "response_id": data.get("id"),
            "reasoning_effort": self.settings.reasoning_effort or None, "max_tokens": max_tokens,
            "input_tokens": tin, "cached_tokens": cached, "output_tokens": tout,
            "reasoning_tokens": reasoning, "cost_usd": round(cost, 8),
            "system": system, "user": user, "response": content,
            "attachments": [a.label for a in attachments],
        })
        return content

    def chat_json(self, **kwargs) -> dict:
        text = self.chat(json_mode=True, **kwargs).strip()
        if text.startswith("```"):
            text = text.strip("`").split("\n", 1)[1].rsplit("```", 1)[0]
        return json.loads(text)

    def chat_yaml(self, **kwargs) -> Any:
        """Ask for YAML (plain text mode, no JSON output mode) and parse it."""
        import yaml
        text = self.chat(json_mode=False, **kwargs).strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1] if "\n" in text else ""
            text = text.rsplit("```", 1)[0]
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError(f"not valid YAML: {str(exc).splitlines()[0]}") from None

    def ask_checked(self, *, run_id: str | None, stage: str, label: str, system: str, user: str,
                    parse: Parser, max_attempts: int = 2, max_tokens: int = 4096,
                    answer_format: str = "json") -> T:
        """Ask for JSON, check it with `parse`, and retry with the problems listed.

        Makes at most `max_attempts` calls, then raises ContractViolation. Budget and
        configuration errors are not retried.
        """
        problems: list[str] = []
        for attempt in range(1, max_attempts + 1):
            prompt = user if attempt == 1 else (
                f"{user}\n\nYour previous answer was rejected. Fix every problem below and return "
                f"the complete corrected {answer_format.upper()}:\n" + "\n".join(f"- {p}" for p in problems))
            ask = self.chat_yaml if answer_format == "yaml" else self.chat_json
            try:
                answer = ask(run_id=run_id, stage=f"{stage}-{attempt}", system=system,
                             user=prompt, max_tokens=max_tokens)
            except ValueError as exc:  # includes json.JSONDecodeError
                value, problems = None, [f"the answer is not valid {answer_format.upper()}: {exc}"]
            else:
                value, problems = parse(answer)
            if value is not None and not problems:
                return value
        raise ContractViolation(f"{label} gave up after {max_attempts} attempts:\n"
                                + "\n".join(f"- {p}" for p in problems))

    def _post(self, body: dict) -> dict:
        """POST to Chat Completions, retrying rate limits and server errors with backoff."""
        for attempt in range(MAX_RETRIES + 1):
            resp = self.client.post(
                f"{self.settings.api_base}/chat/completions",
                headers={"Authorization": f"Bearer {self.settings.api_key}"},
                json=body,
            )
            if resp.status_code not in RETRY_STATUSES or attempt == MAX_RETRIES:
                break
            retry_after = resp.headers.get("retry-after", "")
            delay = float(retry_after) if retry_after.replace(".", "", 1).isdigit() else 0.0
            self._sleep(max(delay, min(30.0, 2 ** attempt + random.random())))
        if resp.is_error:
            raise httpx.HTTPStatusError(
                f"Model API returned {resp.status_code}: {resp.text[:500]}",
                request=resp.request, response=resp)
        return resp.json()
