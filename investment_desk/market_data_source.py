"""
Mock market data source. Swap for a real provider in production.
Deterministic per ticker: seeded from a stable hashlib digest (NOT
Python's salted hash(), which varies per process) via a local Random
instance (no global random state mutation).
"""

import hashlib
import random


def _seeded_rng(*parts: str) -> random.Random:
    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def get_price_history(ticker: str, days: int = 20):
    if not isinstance(days, int) or not (0 < days <= 365):
        raise ValueError("days must be an int in (0, 365]")
    rng = _seeded_rng(ticker, "prices")
    price, out = 100.0, []
    for i in range(days):
        price = max(1.0, price * (1 + rng.uniform(-0.03, 0.035)))
        volume = int(rng.uniform(1_000_000, 5_000_000) * (1.8 if i == days - 3 else 1.0))
        out.append({"day": i + 1, "close": round(price, 2), "volume": volume})
    return {"ticker": ticker, "days": out}


def get_financials(ticker: str):
    rng = _seeded_rng(ticker, "financials")
    return {
        "ticker": ticker,
        "revenue_ttm_musd": round(rng.uniform(200, 5000), 1),
        "revenue_growth_yoy_pct": round(rng.uniform(-5, 35), 1),
        "gross_margin_pct": round(rng.uniform(30, 70), 1),
        "operating_margin_pct": round(rng.uniform(-10, 25), 1),
        "net_debt_to_ebitda": round(rng.uniform(0, 4), 2),
        "free_cash_flow_musd": round(rng.uniform(-100, 800), 1),
    }
