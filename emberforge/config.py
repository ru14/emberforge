"""Settings, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Used when the real prices are not configured: deliberately high, so the
# budget guard errs on the side of refusing calls rather than overspending.
SAFE_DEFAULT_PRICE_IN = 5.0
SAFE_DEFAULT_PRICE_OUT = 15.0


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

    @property
    def model_configured(self) -> bool:
        return bool(self.api_base and self.api_key and self.model)

    @classmethod
    def from_env(cls) -> "Settings":
        home = Path(os.environ.get("EMBERFORGE_HOME", ".emberforge")).resolve()
        return cls(
            api_base=os.environ.get("EMBER_API_BASE", "").rstrip("/"),
            api_key=os.environ.get("EMBER_API_KEY", ""),
            model=os.environ.get("EMBER_MODEL", ""),
            price_in_per_mtok=_float("EMBER_PRICE_IN_PER_MTOK", SAFE_DEFAULT_PRICE_IN),
            price_out_per_mtok=_float("EMBER_PRICE_OUT_PER_MTOK", SAFE_DEFAULT_PRICE_OUT),
            budget_usd=_float("EMBERFORGE_BUDGET_USD", 10.0),
            home=home,
        )
