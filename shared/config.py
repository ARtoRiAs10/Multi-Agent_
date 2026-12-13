"""Typed, validated configuration for the LLM client (single entry point).

Reads only environment variables; fails fast on invalid values instead of
silently falling back. The API key is never logged or repr'd.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_MODEL = "meta-llama/llama-3.3-70b-instruct:free"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1/chat/completions"


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


@dataclass(frozen=True)
class LLMConfig:
    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    api_key: str | None = field(default=None, repr=False)
    timeout_s: float = 30.0
    max_retries: int = 3
    mock: bool = True

    def __post_init__(self) -> None:
        if not self.model or not self.model.strip():
            raise ValueError("LLM model must be a non-empty string")
        if not self.base_url.startswith("https://"):
            raise ValueError("LLM base URL must be https")
        if not (0 < float(self.timeout_s) <= 300):
            raise ValueError("timeout_s must be in (0, 300]")
        if not (0 <= int(self.max_retries) <= 10):
            raise ValueError("max_retries must be in [0, 10]")

    @classmethod
    def from_env(cls, model: str | None = None, mock: bool | None = None) -> LLMConfig:
        api_key = os.environ.get("OPENROUTER_API_KEY") or None
        is_mock = (api_key is None) if mock is None else bool(mock)
        return cls(
            model=model or os.environ.get("OPENROUTER_MODEL") or DEFAULT_MODEL,
            base_url=os.environ.get("OPENROUTER_BASE_URL") or DEFAULT_BASE_URL,
            api_key=None if is_mock else api_key,
            timeout_s=_env_float("OPENROUTER_TIMEOUT_S", 30.0),
            max_retries=_env_int("OPENROUTER_MAX_RETRIES", 3),
            mock=is_mock,
        )
