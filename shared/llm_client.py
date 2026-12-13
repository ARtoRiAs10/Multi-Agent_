"""Shared LLM wrapper backed by OpenRouter (OpenAI-compatible API).

Public API is unchanged from the original per-project copies:
``LLMClient().complete(system, user)`` and
``LLMClient().run_tool_loop(system, user, tools, executor)`` with
Anthropic-style tool schemas converted to OpenAI ``tools`` format.

Hardening vs. the original copies:
- single validated config (shared.config.LLMConfig), env-overridable timeout
- bounded retries with exponential backoff + jitter on 429/5xx/network errors,
  honouring Retry-After (capped); no retries on other 4xx
- structured logging without secrets/PII payloads; per-client usage counters
- malformed responses raise LLMError / degrade gracefully instead of KeyError
- tool-executor exceptions become tool-result strings, not crashes
- mock mode (no API key) clearly labelled; never silently fakes "real" output

Free-tier model availability changes often (the original default
``meta-llama/llama-3.3-70b-instruct:free`` returned HTTP 404 during the
production-grade audit). Set OPENROUTER_MODEL to a currently-available
model from https://openrouter.ai/models?max_price=0 if you hit a 404.
"""

from __future__ import annotations

import json
import logging
import random
import time
from collections.abc import Callable
from typing import Any

import requests

from shared.config import DEFAULT_BASE_URL, LLMConfig

logger = logging.getLogger(__name__)
OPENROUTER_URL = DEFAULT_BASE_URL
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    """LLM call failed (after retries where applicable). No secrets included."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def extract_json_value(text: str) -> Any | None:
    """Extract the first JSON object/array from model text, or None.

    Uses json.JSONDecoder.raw_decode scanning for the first '{' or '[',
    so trailing prose/code fences don't break parsing (the old greedy
    regex ``\\{.*\\}`` corrupted values and spanned multiple objects).
    """
    if not text:
        return None
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(text):
        if ch in "{[":
            try:
                value, _ = decoder.raw_decode(text[idx:])
                return value
            except json.JSONDecodeError:
                continue
    return None


def _retry_after_seconds(resp: Any) -> float | None:
    try:
        raw = resp.headers.get("Retry-After") if hasattr(resp, "headers") else None
        return float(raw) if raw else None
    except (TypeError, ValueError):
        return None


class LLMClient:
    def __init__(
        self,
        model: str | None = None,
        *,
        mock: bool | None = None,
        config: LLMConfig | None = None,
        session: Any = None,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] | None = None,
    ):
        self.config = config or LLMConfig.from_env(model=model, mock=mock)
        self.model = self.config.model
        self.mock = self.config.mock
        self.api_key = self.config.api_key
        self._session = session or requests.Session()
        self._sleep = sleep
        self._jitter = jitter or (lambda: random.uniform(0, 0.25))
        self.usage: dict[str, int] = {
            "calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "retries": 0,
        }

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/earendil-works/pi-coding-agent",
            "X-Title": "Multi-Agent Examples",
        }

    @staticmethod
    def _to_openai_tools(tools: list[dict]) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema", {"type": "object", "properties": {}}),
                },
            }
            for t in tools
        ]

    def _post(self, payload: dict) -> dict:
        last_exc: Exception | None = None
        for attempt in range(self.config.max_retries + 1):
            try:
                resp = self._session.post(
                    self.config.base_url,
                    headers=self._headers(),
                    json=payload,
                    timeout=self.config.timeout_s,
                )
            except requests.RequestException as exc:  # network/timeout: retryable
                last_exc = exc
                if attempt >= self.config.max_retries:
                    raise LLMError(f"OpenRouter request failed: {exc}") from exc
                self._backoff(attempt, None)
                continue
            if resp.status_code < 400:
                self.usage["calls"] += 1
                try:
                    data = resp.json()
                except ValueError as exc:
                    raise LLMError("OpenRouter returned non-JSON response") from exc
                self._record_usage(data)
                return data
            body = (getattr(resp, "text", "") or "")[:500]
            if resp.status_code in _RETRYABLE_STATUS and attempt < self.config.max_retries:
                self._backoff(attempt, _retry_after_seconds(resp))
                continue
            raise LLMError(
                f"OpenRouter API error {resp.status_code}: {body}", status=resp.status_code
            )
        raise LLMError(f"OpenRouter request failed: {last_exc}")

    def _backoff(self, attempt: int, retry_after: float | None) -> None:
        self.usage["retries"] += 1
        delay = retry_after if retry_after is not None else min(8.0, 0.5 * (2**attempt))
        delay = min(float(delay), 30.0) + self._jitter()
        logger.warning("LLM request retry %d in %.2fs", attempt + 1, delay)
        self._sleep(delay)

    def _record_usage(self, data: dict) -> None:
        usage = data.get("usage") or {}
        for key in ("prompt_tokens", "completion_tokens"):
            if isinstance(usage.get(key), int):
                self.usage[key] += usage[key]

    @staticmethod
    def _message_content(data: dict) -> str:
        try:
            return data["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            return ""

    def complete(self, system: str, user: str, max_tokens: int = 1500) -> str:
        if self.mock:
            return self._mock_text(system, user)
        data = self._post(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "max_tokens": max_tokens,
            }
        )
        return self._message_content(data)

    def run_tool_loop(
        self,
        system: str,
        user: str,
        tools: list[dict],
        tool_executor,
        max_turns: int = 8,
        max_tokens: int = 2000,
    ):
        if self.mock:
            return self._mock_tool_loop(system, user, tools, tool_executor)
        messages: list[dict] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        openai_tools = self._to_openai_tools(tools)
        transcript: list[dict] = []
        for _ in range(max(1, max_turns)):
            data = self._post(
                {
                    "model": self.model,
                    "messages": messages,
                    "tools": openai_tools,
                    "max_tokens": max_tokens,
                }
            )
            choices = data.get("choices") or []
            if not choices:
                return "", transcript
            msg = choices[0].get("message") or {}
            tool_calls = msg.get("tool_calls")
            if not tool_calls:
                return msg.get("content") or "", transcript
            messages.append(msg)
            for tc in tool_calls:
                fn = tc.get("function", {}) if isinstance(tc, dict) else {}
                name = fn.get("name", "")
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                    if not isinstance(args, dict):
                        args = {}
                except (json.JSONDecodeError, TypeError):
                    args = {}
                try:
                    result = tool_executor(name, args)
                except Exception as exc:  # executor bug must not crash the loop
                    result = f"[tool error: {exc}]"
                transcript.append({"tool": name, "input": args, "result": result})
                messages.append(
                    {"role": "tool", "tool_call_id": tc.get("id", ""), "content": str(result)}
                )
        return "[max_turns reached without final answer]", transcript

    # --- offline mock fallbacks (no API key needed); output is labelled mock ---
    @staticmethod
    def _mock_text(system: str, user: str) -> str:
        return (
            "[MOCK LLM RESPONSE \u2014 set OPENROUTER_API_KEY for real output]\n"
            f"System focus: {system[:120]}...\n"
            "Given input, a reasonable placeholder analysis/decision was generated."
        )

    def _mock_tool_loop(self, system, user, tools, tool_executor):
        transcript = []
        for t in tools:
            props = t.get("input_schema", {}).get("properties", {})
            fake_input: dict[str, Any] = {}
            for k, v in props.items():
                typ = v.get("type")
                fake_input[k] = (
                    "example"
                    if typ == "string"
                    else 1
                    if typ == "integer"
                    else 1000.0
                    if typ == "number"
                    else []
                    if typ == "array"
                    else None
                )
            try:
                result = tool_executor(t["name"], fake_input)
            except Exception as e:
                result = f"[mock tool call error: {e}]"
            transcript.append({"tool": t["name"], "input": fake_input, "result": result})
        final_text = (
            "[MOCK MODE] Ran available tools once each for demonstration. "
            "Set OPENROUTER_API_KEY to get real multi-step reasoning instead "
            "of this placeholder."
        )
        return final_text, transcript
