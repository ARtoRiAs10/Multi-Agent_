"""Backward-compatible shim: the shared client now lives in <repo-root>/shared/.

Kept so existing `from llm_client import LLMClient` imports (and running
`python agents.py` inside this folder) keep working. Run from a full
repo checkout; this folder is no longer standalone-copyable by design
(the alternative was three copies drifting apart again).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared.config import DEFAULT_BASE_URL as OPENROUTER_URL  # noqa: E402,F401
from shared.llm_client import LLMClient, LLMError, extract_json_value  # noqa: E402,F401

__all__ = ["LLMClient", "LLMError", "extract_json_value", "OPENROUTER_URL"]
