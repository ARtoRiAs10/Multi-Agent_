# Changelog
Format follows [Keep a Changelog](https://keepachangelog.com/). Unreleased
machine-generated/mock outputs are labelled as such and must not be treated
as reviewed results.

## [Unreleased]
### Added
- `shared/` package: single validated LLM config + hardened OpenRouter client
  (retries with backoff, timeouts, typed errors, usage counters, safe JSON
  extraction); per-project `llm_client.py` shims for backward compatibility.
- Offline pytest suite (18 tests, stubbed LLM, golden mock cases), ruff/mypy
  gates, GitHub Actions CI, Dependabot, pre-commit (ruff + gitleaks).
- Root README/CONTRIBUTING/SECURITY/CHANGELOG, `.env.example`, `.gitignore`,
  `pyproject.toml`, bounded `requirements*.txt`, non-root `Dockerfile`,
  `AUDIT.md` (production-grade audit with findings P0–P2).

### Fixed
- Default model 404: stale free-model slug crashed all three apps with a real
  key — now env-configurable with a clear error.
- Mock mode fabricated decisions (all leads scored 50/disqualified;
  feature-dev emitted prose as code and never converged) — labelled,
  deterministic heuristics/stubs; outputs carry `mock_mode` metadata.
- Non-deterministic mock market data (`hash()` salt + global `random.seed`)
  → stable `hashlib` seeding with a local `Random`.
- Feature-dev Tester now runs generated code with a scrubbed environment
  (no API keys inherited), `sys.executable`, temp cwd, timeout, and an
  opt-out kill-switch. Still not a sandbox — see `SECURITY.md`.
- Fragile LLM JSON parsing (greedy regex, unguarded keys, unclamped scores)
  replaced with validated extraction/clamping at every boundary.
- Dashboards: paths resolved relative to the dashboard file, subprocess with
  timeout + validated ticker, division-by-zero/empty-data guards.
- Generated `*_result.json` files untracked and git-ignored.
- Gitleaks false positive on the `.env.example` placeholder key: placeholder
  removed (empty value = mock mode) and a narrowly-scoped allowlist added
  for the historical placeholder; PR-comment permission warning fixed in CI.
