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

import sys
import json
import re
from dataclasses import dataclass, field
from llm_client import LLMClient
import market_data_source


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
    {"name": "get_price_history", "description": "Get recent daily close prices and volume for a ticker.",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}}, "required": ["ticker"]}},
]

FUNDAMENTALS_TOOLS = [
    {"name": "get_financials", "description": "Get key financial statement metrics for a ticker (revenue, margins, debt, cash flow).",
     "input_schema": {"type": "object", "properties": {"ticker": {"type": "string"}}, "required": ["ticker"]}},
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

    summary, _ = llm.run_tool_loop(MARKET_SYSTEM, f"Ticker: {ticker}", MARKET_TOOLS, executor, max_turns=3)
    bb.write(ticker, "market_summary", summary)
    bus.post(Message("MarketDataAgent", ticker, "market_summary", {"summary": summary}))
    return summary


# ---------------------------------------------------------------------------
# Fundamentals Agent
# ---------------------------------------------------------------------------

FUNDAMENTALS_SYSTEM = """You are the Fundamentals Agent. Use get_financials to pull financial statement
data for the ticker, then summarize financial health (growth, margins,
leverage, cash generation) in 2-4 sentences. Respond with ONLY that summary text."""


def run_fundamentals_agent(llm: LLMClient, ticker: str, bb: Blackboard, bus: MessageBus):
    raw = market_data_source.get_financials(ticker)
    bb.write(ticker, "financials_raw", raw)

    def executor(name, tool_input):
        return json.dumps(market_data_source.get_financials(tool_input.get("ticker", ticker)))

    summary, _ = llm.run_tool_loop(FUNDAMENTALS_SYSTEM, f"Ticker: {ticker}", FUNDAMENTALS_TOOLS, executor, max_turns=3)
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
    price_history = bb.read(ticker, "price_history_raw")
    closes = [p["close"] for p in price_history["days"]]
    daily_returns = [(closes[i] - closes[i-1]) / closes[i-1] for i in range(1, len(closes))]
    vol = (sum((r - sum(daily_returns)/len(daily_returns))**2 for r in daily_returns) / len(daily_returns)) ** 0.5
    bb.write(ticker, "computed_volatility", vol)

    user = (f"Ticker: {ticker}\nComputed daily return std-dev (volatility): {vol:.4f}\n"
            f"Market summary: {bb.read(ticker, 'market_summary')}\n"
            f"Fundamentals summary: {bb.read(ticker, 'fundamentals_summary')}")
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
    user = (f"Ticker: {ticker}\n"
            f"Market Data: {bb.read(ticker, 'market_summary')}\n"
            f"Fundamentals: {bb.read(ticker, 'fundamentals_summary')}\n"
            f"Risk: {bb.read(ticker, 'risk_summary')}")
    text = llm.complete(PM_SYSTEM, user, max_tokens=500)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        rec = json.loads(m.group(0)) if m else None
    except Exception:
        rec = None
    if rec is None:
        rec = {"recommendation": "hold", "conviction": "low", "reasoning": text}
    bb.write(ticker, "recommendation", rec)
    bus.post(Message("PortfolioManagerAgent", ticker, "recommendation", rec))
    return rec


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def run_investment_analysis(ticker: str):
    llm = LLMClient()
    bb = Blackboard()
    bus = MessageBus()

    print(f"\n=== Analyzing {ticker} ===\n")
    run_market_data_agent(llm, ticker, bb, bus)
    run_fundamentals_agent(llm, ticker, bb, bus)
    run_risk_agent(llm, ticker, bb, bus)
    rec = run_portfolio_manager(llm, ticker, bb, bus)

    print("\n" + "=" * 70)
    print(f"FINAL RECOMMENDATION for {ticker}: {rec['recommendation'].upper()} "
          f"(conviction: {rec['conviction']})")
    print(rec["reasoning"])
    return rec, bb, bus


if __name__ == "__main__":
    ticker = sys.argv[1] if len(sys.argv) > 1 else "ACME"
    rec, bb, bus = run_investment_analysis(ticker)

    result = {
        "ticker": ticker,
        "price_history": bb.read(ticker, "price_history_raw"),
        "financials": bb.read(ticker, "financials_raw"),
        "market_summary": bb.read(ticker, "market_summary"),
        "fundamentals_summary": bb.read(ticker, "fundamentals_summary"),
        "risk_summary": bb.read(ticker, "risk_summary"),
        "computed_volatility": bb.read(ticker, "computed_volatility"),
        "recommendation": rec,
        "message_log": [{"sender": m.sender, "kind": m.kind, "content": m.content} for m in bus.log],
    }
    with open("investment_result.json", "w") as f:
        json.dump(result, f, indent=2)
    print("\n[saved] investment_result.json (used by dashboard.py)")
