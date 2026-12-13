# Contributing

## Setup
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pre-commit install   # optional
```

## Gates (must pass before opening a PR — same as CI)
```bash
ruff check .
ruff format --check .
mypy shared
pytest
```
Tests are offline and deterministic: stub the LLM (see `tests/conftest.py`
`StubLLM`), never call the network or require a real API key.

## Conventions
- Conventional commits: `feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `chore:`.
- Smallest safe change; don't swap stacks or add dependencies without saying why.
- Never commit secrets, `.env` files, or generated `*_result.json` outputs
  (git-ignored). Model output is untrusted: validate/clamp it at boundaries.
- Prompts live as named `*_SYSTEM` constants in each `agents.py`; if you add
  or change one, add/adjust a test case that covers the expected behaviour.
- Update `CHANGELOG.md` for user-visible changes.
