"""
Investment Analysis Desk — Multi-Agent System
===============================================
Four agents share a "blackboard" (shared memory dict) coordinated by a simple
message bus:
  - MarketDataAgent:  pulls price/volume trends via a tool
  - FundamentalsAgent: analyzes financial statements via a tool
  - RiskAgent:         flags volatility & downside scenarios from market data
  - PortfolioManagerAgent: synthesizes all three into a buy/hold/sell call

Communication protocol: every agent reads/writes to a shared `Blackboard`
object keyed by ticker, and also posts a Message to the MessageBus so the
full reasoning trail is auditable. Agents run in a fixed pipeline order here
(Market Data + Fundamentals -> Risk -> PM) since each downstream agent
depends on upstream outputs, but the same Blackboard/bus pattern generalizes
to agents triggered asynchronously by new blackboard writes.

Run:
    export OPENROUTER_API_KEY=sk-or-v1-...   # optional, omit for mock mode (free key: https://openrouter.ai/keys)
    python agents.py ACME
"""

import argparse
import json
import math
import re
import statistics
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import market_data_source
from llm_client import LLMClient, extract_json_value

TICKER_RE = re.compile(r"^[A-Z0-9.\-]{1,12}$")


def normalize_ticker(ticker: str) -> str:
    """Validate/normalize a ticker symbol; the only user-input entry point."""
    normalized = str(ticker).strip().upper()
    if not TICKER_RE.match(normalized):
        raise ValueError(f"invalid ticker symbol: {ticker!r}")
    return normalized


def compute_volatility(closes: list[float]) -> float:
    """Population stdev of daily returns; 0.0 for degenerate input (no div-by-zero)."""
    closes = [float(c) for c in closes if c and float(c) > 0]
    if len(closes) < 2:
        return 0.0
    returns = [(closes[i] - closes[i - 1]) / closes[i - 1] for i in range(1, len(closes))]
    vol = statistics.pstdev(returns) if len(returns) > 1 else 0.0
    return vol if math.isfinite(vol) else 0.0


# ---------------------------------------------------------------------------
# Shared memory (blackboard) + message bus
# ---------------------------------------------------------------------------


class Blackboard:
    def __init__(self):
        self._store = {}

    def write(self, ticker: str, key: str, value):
        self._store.setdefault(ticker, {})[key] = value

    def read(self, ticker: str, key: str = None):
        entry = self._store.get(ticker, {})
        return entry if key is None else entry.get(key)


@dataclass
class Message:
    sender: str
    ticker: str
    kind: str
    content: dict


class MessageBus:
    def __init__(self):
        self.log = []

    def post(self, msg: Message):
        self.log.append(msg)
        print(f"[{msg.sender} -> bus] ({msg.kind}) {json.dumps(msg.content)[:160]}")


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

MARKET_TOOLS = [
    {
        "name": "get_price_history",
        "description": "Get recent daily close prices and volume for a ticker.",
        "input_schema": {
            "type": "object",
            "properties": {"ticker": {"type": "string"}},
            "required": ["ticker"],
        },
    },
]

FUNDAMENTALS_TOOLS = [
    {
        "name": "get_financials",
        "description": (
            "Get key financial statement metrics for a ticker (revenue, margins, debt, cash flow)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"ticker": {"type": "string"}},
            "required": ["ticker"],
        },
    },
]


# ---------------------------------------------------------------------------
# Market Data Agent
# ---------------------------------------------------------------------------

MARKET_SYSTEM = """You are the Market Data Agent. Use get_price_history to pull recent price/volume
data for the ticker, then summarize the trend (direction, momentum, notable
volume spikes) in 2-4 sentences. Respond with ONLY that summary text (no tool
call needed in your final message)."""


def run_market_data_agent(llm: LLMClient, ticker: str, bb: Blackboard, bus: MessageBus):
    raw = market_data_source.get_price_history(ticker)
    bb.write(ticker, "price_history_raw", raw)

    def executor(name, tool_input):
        return json.dumps(market_data_source.get_price_history(tool_input.get("ticker", ticker)))

    summary, _ = llm.run_tool_loop(
        MARKET_SYSTEM, f"Ticker: {ticker}", MARKET_TOOLS, executor, max_turns=3
    )
    bb.write(ticker, "market_summary", summary)
    bus.post(Message("MarketDataAgent", ticker, "market_summary", {"summary": summary}))
    return summary


# ---------------------------------------------------------------------------
# Fundamentals Agent
# ---------------------------------------------------------------------------

FUNDAMENTALS_SYSTEM = """You are the Fundamentals Agent. Use get_financials to pull financial
data for the ticker, then summarize financial health (growth, margins,
leverage, cash generation) in 2-4 sentences. Respond with ONLY that summary text."""


def run_fundamentals_agent(llm: LLMClient, ticker: str, bb: Blackboard, bus: MessageBus):
    raw = market_data_source.get_financials(ticker)
    bb.write(ticker, "financials_raw", raw)

    def executor(name, tool_input):
        return json.dumps(market_data_source.get_financials(tool_input.get("ticker", ticker)))

    summary, _ = llm.run_tool_loop(
        FUNDAMENTALS_SYSTEM, f"Ticker: {ticker}", FUNDAMENTALS_TOOLS, executor, max_turns=3
    )
    bb.write(ticker, "fundamentals_summary", summary)
    bus.post(Message("FundamentalsAgent", ticker, "fundamentals_summary", {"summary": summary}))
    return summary


# ---------------------------------------------------------------------------
# Risk Agent — no tools, reasons over blackboard data already gathered
# ---------------------------------------------------------------------------

RISK_SYSTEM = """You are the Risk Agent. Given the raw price history (with daily closes) and the
market/fundamentals summaries already gathered, compute a qualitative
volatility assessment and identify 1-3 concrete downside scenarios. Respond
with ONLY 2-4 sentences."""


def run_risk_agent(llm: LLMClient, ticker: str, bb: Blackboard, bus: MessageBus):
    price_history = bb.read(ticker, "price_history_raw") or {"days": []}
    closes = [p["close"] for p in price_history.get("days", [])]
    vol = compute_volatility(closes)
    bb.write(ticker, "computed_volatility", vol)

    user = (
        f"Ticker: {ticker}\nComputed daily return std-dev (volatility): {vol:.4f}\n"
        f"Market summary: {bb.read(ticker, 'market_summary')}\n"
        f"Fundamentals summary: {bb.read(ticker, 'fundamentals_summary')}"
    )
    summary = llm.complete(RISK_SYSTEM, user, max_tokens=400)
    bb.write(ticker, "risk_summary", summary)
    bus.post(Message("RiskAgent", ticker, "risk_summary", {"summary": summary, "volatility": vol}))
    return summary


# ---------------------------------------------------------------------------
# Portfolio Manager Agent — synthesizes everything into a recommendation
# ---------------------------------------------------------------------------

PM_SYSTEM = """You are the Portfolio Manager Agent. Synthesize the market data, fundamentals,
and risk analysis below into a single recommendation. Respond with ONLY JSON:
{"recommendation": "buy"|"hold"|"sell", "conviction": "low"|"medium"|"high",
"reasoning": "3-5 sentence synthesis referencing all three inputs"}"""


def run_portfolio_manager(llm: LLMClient, ticker: str, bb: Blackboard, bus: MessageBus):
    user = (
        f"Ticker: {ticker}\n"
        f"Market Data: {bb.read(ticker, 'market_summary')}\n"
        f"Fundamentals: {bb.read(ticker, 'fundamentals_summary')}\n"
        f"Risk: {bb.read(ticker, 'risk_summary')}"
    )
    text = llm.complete(PM_SYSTEM, user, max_tokens=500)
    rec = extract_json_value(text)
    if not isinstance(rec, dict) or rec.get("recommendation") not in ("buy", "hold", "sell"):
        keep = rec.get("reasoning") if isinstance(rec, dict) else None
        rec = {
            "recommendation": "hold",
            "conviction": "low",
            "reasoning": str(keep) if keep else text,
        }
    if rec.get("conviction") not in ("low", "medium", "high"):
        rec["conviction"] = "low"
    rec["reasoning"] = str(rec.get("reasoning") or text)
    bb.write(ticker, "recommendation", rec)
    bus.post(Message("PortfolioManagerAgent", ticker, "recommendation", rec))
    return rec


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


def run_investment_analysis(ticker: str, llm: LLMClient | None = None):
    ticker = normalize_ticker(ticker)
    llm = llm or LLMClient()
    bb = Blackboard()
    bus = MessageBus()

    print(f"\n=== Analyzing {ticker} ===\n")
    run_market_data_agent(llm, ticker, bb, bus)
    run_fundamentals_agent(llm, ticker, bb, bus)
    run_risk_agent(llm, ticker, bb, bus)
    rec = run_portfolio_manager(llm, ticker, bb, bus)

    print("\n" + "=" * 70)
    print(
        f"FINAL RECOMMENDATION for {ticker}: {rec['recommendation'].upper()} "
        f"(conviction: {rec['conviction']})"
    )
    print(rec["reasoning"])
    return rec, bb, bus


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("ticker", nargs="?", default="ACME")
    parser.add_argument("--output", default=str(Path(__file__).with_name("investment_result.json")))
    args = parser.parse_args(argv)
    ticker = normalize_ticker(args.ticker)
    llm = LLMClient()
    rec, bb, bus = run_investment_analysis(ticker, llm=llm)

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mock_mode": llm.mock,
        "model": llm.model,
        "ticker": ticker,
        "price_history": bb.read(ticker, "price_history_raw"),
        "financials": bb.read(ticker, "financials_raw"),
        "market_summary": bb.read(ticker, "market_summary"),
        "fundamentals_summary": bb.read(ticker, "fundamentals_summary"),
        "risk_summary": bb.read(ticker, "risk_summary"),
        "computed_volatility": bb.read(ticker, "computed_volatility"),
        "recommendation": rec,
        "message_log": [
            {"sender": m.sender, "kind": m.kind, "content": m.content} for m in bus.log
        ],
    }
    Path(args.output).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"\n[saved] {args.output} (used by dashboard.py)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
