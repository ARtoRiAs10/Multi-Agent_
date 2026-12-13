# Multi-Agent Automated Feature Development

Four agents collaborate through an explicit `MessageBus` (in-memory here;
swap for Kafka/SQS/Redis pub-sub in production) to implement a feature:

- **Planner** — decomposes the feature request into 2-4 subtasks (one function each)
- **Coder** — implements/fixes each subtask given the spec (+ feedback on retries)
- **Tester** — writes pytest-style tests AND actually executes them in a
  subprocess (real code execution, not simulated)
- **Reviewer** — critiques code quality and test results, approves or sends
  back to Coder with specific feedback

**Termination condition** (per subtask): loop Coder → Tester → Reviewer until
`tests passed AND reviewer approved`, or `max_iterations` (default 3) is hit.

## Files
- `agents.py` — all four agent roles, the message bus, and the orchestration loop
- `llm_client.py` — shared OpenRouter (OpenAI-compatible) tool-use loop wrapper, defaults to a free model (mock fallback if no API key)

## Setup & run
```bash
pip install -r requirements.txt
export OPENROUTER_API_KEY=sk-or-v1-...   # optional — omit for offline mock mode; get a free key at https://openrouter.ai/keys
python agents.py
```

Note: tests are executed for real via `subprocess.run(["python3", ...])` in a
temp file — no sandboxing beyond a 10s timeout, so only run generated code you
trust (as with any code-gen agent).

Edit the `feature_request` string at the bottom of `agents.py` to try your own feature.

## Visual dashboard (Streamlit)
A dashboard is included (`dashboard.py`) with charts built from plotly/pandas.
It reads the same result file the CLI agent writes, and also has a button to
re-run the agent for you.

```bash
python agents.py        # generates feature_dev_result.json (or use the sidebar button)
streamlit run dashboard.py
```
Then open the URL streamlit prints (usually http://localhost:8501).

## Production notes (see ../AUDIT.md)
- Shared, hardened LLM client now lives in `../shared/` (`llm_client.py` here
  is a compatibility shim) — run from a full repo checkout.
- Without `OPENROUTER_API_KEY` this runs in labelled mock mode; outputs carry
  `mock_mode` metadata and are placeholders, not real results.
- ⚠️ The Tester executes LLM-generated code with a scrubbed environment and a
  timeout, which is **not a sandbox**. Never expose this demo to untrusted
  users; set `FEATURE_DEV_ALLOW_CODE_EXECUTION=0` to disable execution.
