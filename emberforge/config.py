"""Settings, read from environment variables or a .env file (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Meta Model API defaults (dev.meta.ai/docs/quickstart and /docs/models).
DEFAULT_API_BASE = "https://api.meta.ai/v1"
DEFAULT_MODEL = "muse-ember-1.0"

# Used when prices are not configured: deliberately high, so the budget guard errs on
# the side of refusing calls rather than overspending.
SAFE_DEFAULT_PRICE_IN = 5.0
SAFE_DEFAULT_PRICE_OUT = 15.0

# Requests whose input exceeds this are billed at the long-context rate for all tokens.
LONG_CONTEXT_TOKENS = 200_000
LONG_CONTEXT_MULTIPLIER = 3.0


def load_dotenv(path: Path = Path(".env")) -> None:
    """Read KEY=VALUE lines from .env into the environment, without overriding real variables."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    return float(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    api_base: str
    api_key: str
    model: str
    price_in_per_mtok: float
    price_out_per_mtok: float
    budget_usd: float
    home: Path  # where the run store and run folders live
    price_cached_per_mtok: float | None = None  # None: same as uncached input
    reasoning_effort: str = "low"  # "" sends nothing and the API default ("max") applies
    json_mode: str = "json_object"  # or "none": rely on the prompt alone

    @property
    def model_configured(self) -> bool:
        return bool(self.api_base and self.api_key and self.model)

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        home = Path(os.environ.get("EMBERFORGE_HOME", ".emberforge")).resolve()
        price_in = _float("EMBER_PRICE_IN_PER_MTOK", SAFE_DEFAULT_PRICE_IN)
        cached_raw = os.environ.get("EMBER_PRICE_CACHED_PER_MTOK", "").strip()
        return cls(
            api_base=os.environ.get("EMBER_API_BASE", DEFAULT_API_BASE).rstrip("/"),
            # MODEL_API_KEY is the name Meta's docs use.
            api_key=os.environ.get("EMBER_API_KEY") or os.environ.get("MODEL_API_KEY", ""),
            model=os.environ.get("EMBER_MODEL", DEFAULT_MODEL),
            price_in_per_mtok=price_in,
            price_out_per_mtok=_float("EMBER_PRICE_OUT_PER_MTOK", SAFE_DEFAULT_PRICE_OUT),
            price_cached_per_mtok=float(cached_raw) if cached_raw else None,
            budget_usd=_float("EMBERFORGE_BUDGET_USD", 8.0),
            reasoning_effort=os.environ.get("EMBER_REASONING_EFFORT", "low").strip(),
            json_mode=os.environ.get("EMBER_JSON_MODE", "json_object").strip(),
            home=home,
        )
