"""Shared code for all multi-agent examples in this repo.

Single implementation of the LLM client and configuration so fixes
(retries, timeouts, secret handling) land once instead of in three
near-identical copies. Per-project ``llm_client.py`` files are thin
shims re-exporting from here for backward compatibility.
"""

from shared.config import LLMConfig
from shared.llm_client import LLMClient, LLMError, extract_json_value

__all__ = ["LLMClient", "LLMConfig", "LLMError", "extract_json_value"]
