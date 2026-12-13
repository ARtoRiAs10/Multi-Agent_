# Investment Analysis Desk — Multi-Agent System

Four agents analyze a stock ticker and produce a buy/hold/sell call:

- **MarketDataAgent** — tool: `get_price_history`; summarizes price/volume trend
- **FundamentalsAgent** — tool: `get_financials`; summarizes financial health
- **RiskAgent** — computes volatility from price history + reasons over the
  market/fundamentals summaries to flag downside scenarios
- **PortfolioManagerAgent** — synthesizes all three into a structured
  recommendation with conviction level and reasoning

## Communication protocol
A shared **Blackboard** (`ticker -> {key: value}` dict) is how agents pass
data downstream — each agent writes its output, later agents read whatever
they need from it. In parallel, every agent also posts a `Message` to a
**MessageBus** so the full reasoning trail is logged/auditable. Agents run in
a fixed pipeline (Market Data + Fundamentals → Risk → PM) because of the
data dependency, but the Blackboard/bus pattern generalizes to agents
triggered asynchronously off new blackboard writes (e.g. via pub/sub).

## Files
- `agents.py` — Blackboard, MessageBus, all 4 agents, orchestration
- `market_data_source.py` — mock price/financials data (swap for a real market data API)
- `llm_client.py` — shared OpenRouter (OpenAI-compatible) tool-use loop wrapper, defaults to a free model (mock fallback if no API key)

## Setup & run
```bash
pip install -r requirements.txt
export OPENROUTER_API_KEY=sk-or-v1-...   # optional — omit for offline mock mode; get a free key at https://openrouter.ai/keys
python agents.py ACME
```

## Visual dashboard (Streamlit)
A dashboard is included (`dashboard.py`) with charts built from plotly/pandas.
It reads the same result file the CLI agent writes, and also has a button to
re-run the agent for you.

```bash
python agents.py ACME        # generates investment_result.json (or use the sidebar button)
streamlit run dashboard.py
```
Then open the URL streamlit prints (usually http://localhost:8501).

## Production notes (see ../AUDIT.md)
- Shared, hardened LLM client now lives in `../shared/` (`llm_client.py` here
  is a compatibility shim) — run from a full repo checkout.
- Without `OPENROUTER_API_KEY` this runs in labelled mock mode; outputs carry
  `mock_mode` metadata and are placeholders, not real results.
