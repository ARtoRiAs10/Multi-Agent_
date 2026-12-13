# Marketing / Sales Multi-Agent System

- **LeadQualificationAgent** — scores an inbound lead 0-100 from CRM data
- **OutreachAgent** — drafts a personalized cold email from the lead's profile
- **NegotiationAgent** — handles pricing questions using a guardrailed tool
  (`propose_price` is rejected in code if below the price floor;
  `escalate_to_human` for anything out of bounds)
- **OrchestratorAgent** — routes the lead through the pipeline and decides
  when to hand off to a human rep

## Shared state schema (`LeadState`)
```python
lead_id, stage, score, score_reasoning, outreach_email,
negotiation_log: [{question, outcome}], handoff_reason,
history: [{agent, action, detail, stage_after}]   # full audit trail
```
All agents read/write this one object; the Orchestrator is the only agent
that changes `stage`, keeping routing logic centralized and inspectable.

## Handoff logic
- Score below `qualification_score_threshold` (60) → disqualified, no further action
- Pricing request below `min_price_usd` floor → guardrail rejects it in code
  (not just prompted), agent must call `escalate_to_human`
- Any escalation → `stage = human_handoff`, reason logged for the human rep

## Files
- `agents.py` — shared state, guardrails, all 4 agents, orchestrator, 3 demo scenarios
- `crm_data.py` — mock CRM records (swap for real Salesforce/HubSpot API)
- `llm_client.py` — shared OpenRouter (OpenAI-compatible) tool-use loop wrapper, defaults to a free model (mock fallback if no API key)

## Setup & run
```bash
pip install -r requirements.txt
export OPENROUTER_API_KEY=sk-or-v1-...   # optional — omit for offline mock mode; get a free key at https://openrouter.ai/keys
python agents.py
```
Runs 3 scenarios: in-guardrail negotiation, out-of-guardrail → human handoff,
and an early disqualification.

## Visual dashboard (Streamlit)
A dashboard is included (`dashboard.py`) with charts built from plotly/pandas.
It reads the same result file the CLI agent writes, and also has a button to
re-run the agent for you.

```bash
python agents.py        # generates marketing_result.json (or use the sidebar button)
streamlit run dashboard.py
```
Then open the URL streamlit prints (usually http://localhost:8501).

## Production notes (see ../AUDIT.md)
- Shared, hardened LLM client now lives in `../shared/` (`llm_client.py` here
  is a compatibility shim) — run from a full repo checkout.
- Without `OPENROUTER_API_KEY` this runs in labelled mock mode; outputs carry
  `mock_mode` metadata and are placeholders, not real results.
