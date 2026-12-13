# Security policy

## Reporting
Open a private vulnerability report via GitHub Security Advisories, or email
the maintainers. Please do not file public issues for security problems.
Include reproduction steps; never attach real API keys.

## Handling secrets
- `OPENROUTER_API_KEY` comes from the environment only (`.env.example` is a
  template). Never commit a real key. If one is ever committed, it must be
  rotated — removing it from the tree does not purge git history.
- The LLM client never logs request headers, keys, or full payloads.

## Known risk: LLM-generated code execution
`feature_dev_multiagent` executes model-generated code in a subprocess with
a scrubbed environment and timeout. That is defence-in-depth, **not a
sandbox**. Do not deploy it where untrusted users can influence the feature
request. Set `FEATURE_DEV_ALLOW_CODE_EXECUTION=0` to disable execution.

## Model output is untrusted
Prices, scores, recommendations, and code from the model are validated and
clamped in code (guardrails, enums, ranges) before they drive decisions —
prompt text alone is never the enforcement mechanism.
