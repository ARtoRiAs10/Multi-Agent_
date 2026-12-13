# Multi-Agent Examples

Three small, independent multi-agent systems built on a shared LLM client
(OpenRouter, OpenAI-compatible). Each has a CLI (`agents.py`) and a
Streamlit dashboard (`dashboard.py`) that renders the CLI's JSON output.

| Project | What it does |
|---|---|
| `feature_dev_multiagent/` | Planner → Coder → Tester → Reviewer loop that implements a feature request and iterates until tests pass and the reviewer approves |
| `investment_desk/` | Market-data + fundamentals + risk agents → portfolio-manager buy/hold/sell recommendation |
| `marketing_sales_multiagent/` | Lead qualification → outreach drafting → guardrailed pricing negotiation with human handoff |

## Quick start (works offline, no key needed)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt     # runtime + test/lint tools

python investment_desk/agents.py ACME                 # mock mode (placeholder output, labelled)
python marketing_sales_multiagent/agents.py
python feature_dev_multiagent/agents.py --max-iterations 1

streamlit run investment_desk/dashboard.py            # http://localhost:8501
```

Without `OPENROUTER_API_KEY` every app runs in deterministic **mock mode**:
outputs are placeholders, clearly flagged (`mock_mode: true` in the JSON,
banner in the dashboards) — never treat them as real results.

## Configuration

One validated entry point: `shared/config.py`. Copy `.env.example` to `.env`
or export variables. Key ones:

| Variable | Default | Meaning |
|---|---|---|
| `OPENROUTER_API_KEY` | *(unset → mock mode)* | Free key from https://openrouter.ai/keys |
| `OPENROUTER_MODEL` | `meta-llama/llama-3.3-70b-instruct:free` | Free slugs rotate/retire often; if calls 404, pick a live one at https://openrouter.ai/models?max_price=0 |
| `OPENROUTER_TIMEOUT_S` / `OPENROUTER_MAX_RETRIES` | `30` / `3` | Per-call timeout; retries on 429/5xx/network errors with backoff |
| `FEATURE_DEV_ALLOW_CODE_EXECUTION` | `1` | Set `0` to forbid executing LLM-generated code in the feature-dev demo |

> ⚠️ The feature-dev Tester executes LLM-generated code in a subprocess with a
> scrubbed environment and a timeout, but **that is not a sandbox**. Never
> expose that demo (or its dashboard) to untrusted users. See `AUDIT.md` (P0-1).

## Layout

```
shared/            # single LLM client + validated config used by all three projects
  llm_client.py    # complete() / run_tool_loop(), retries, usage counters, mock mode
  config.py        # LLMConfig.from_env()
feature_dev_multiagent/   investment_desk/   marketing_sales_multiagent/
  agents.py        # agents + orchestration (CLI: python agents.py --help)
  dashboard.py     # Streamlit UI over the generated *_result.json
  llm_client.py    # thin shim re-exporting shared.llm_client (back-compat)
tests/             # offline pytest suite (stubbed LLM, no network/keys)
AUDIT.md           # production-grade audit: findings, evidence, gates
```

Run from a full repo checkout: each project's `llm_client.py` shim imports
`shared/` from the repo root, so copying a single subfolder elsewhere no
longer works (that trade-off killed the triplicated client — see `AUDIT.md`).

## Development

```bash
pip install -r requirements-dev.txt
ruff check . && ruff format --check . && mypy shared && pytest
pre-commit install   # optional: ruff + gitleaks on commit
```

## Docker (one dashboard per image)

```bash
docker build --build-arg APP_DIR=investment_desk -t investment-desk .
docker run -p 8501:8501 -e OPENROUTER_API_KEY investment-desk
```

See `CONTRIBUTING.md`, `SECURITY.md`, and `CHANGELOG.md`.
