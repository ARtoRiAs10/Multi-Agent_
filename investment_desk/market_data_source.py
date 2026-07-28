"""
Mock market data source. Swap for a real provider (e.g. Polygon, IEX, Alpha
Vantage, Bloomberg API) in production.
"""

import random


def get_price_history(ticker: str, days: int = 20):
    random.seed(hash(ticker) % (10**6))
    price = 100.0
    out = []
    for i in range(days):
        drift = random.uniform(-0.03, 0.035)
        price = max(1.0, price * (1 + drift))
        volume = int(random.uniform(1_000_000, 5_000_000) * (1.8 if i in (days - 3,) else 1.0))
        out.append({"day": i + 1, "close": round(price, 2), "volume": volume})
    return {"ticker": ticker, "days": out}


def get_financials(ticker: str):
    random.seed((hash(ticker) + 1) % (10**6))
    return {
        "ticker": ticker,
        "revenue_ttm_musd": round(random.uniform(200, 5000), 1),
        "revenue_growth_yoy_pct": round(random.uniform(-5, 35), 1),
        "gross_margin_pct": round(random.uniform(30, 70), 1),
        "operating_margin_pct": round(random.uniform(-10, 25), 1),
        "net_debt_to_ebitda": round(random.uniform(0, 4), 2),
        "free_cash_flow_musd": round(random.uniform(-100, 800), 1),
    }
