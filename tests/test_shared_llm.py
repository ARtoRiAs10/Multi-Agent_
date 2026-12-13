import pytest

from shared.config import LLMConfig
from shared.llm_client import LLMClient, LLMError, extract_json_value


class Resp:
    def __init__(self, status=200, data=None, text="", headers=None):
        self.status_code = status
        self._data = data or {}
        self.text = text
        self.headers = headers or {}

    def json(self):
        return self._data


class SeqSession:
    def __init__(self, resps):
        self.resps = list(resps)
        self.calls = 0

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls += 1
        return self.resps.pop(0)


def make_client(resps, **kw):
    cfg = LLMConfig(model="m", api_key="test-key", mock=False, max_retries=2)
    return LLMClient(
        config=cfg, session=SeqSession(resps), sleep=lambda s: None, jitter=lambda: 0.0
    )


def ok(content="hello"):
    return Resp(
        200,
        {
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4},
        },
    )


def test_mock_mode_needs_no_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    c = LLMClient()
    assert c.mock is True
    assert "[MOCK" in c.complete("s", "u")


def test_config_rejects_bad_timeout(monkeypatch):
    monkeypatch.setenv("OPENROUTER_TIMEOUT_S", "not-a-number")
    with pytest.raises(ValueError):
        LLMConfig.from_env()
    with pytest.raises(ValueError):
        LLMConfig(timeout_s=0)


def test_extract_json_value():
    assert extract_json_value('prose {"a": 1} trailing') == {"a": 1}
    assert extract_json_value("x [1, 2] y") == [1, 2]
    assert extract_json_value("no json") is None
    assert extract_json_value('```json\n{"b": true}\n```') == {"b": True}


def test_complete_retries_on_429_then_succeeds_and_counts_usage():
    c = make_client([Resp(429, text="rate limited"), ok("done")])
    assert c.complete("s", "u") == "done"
    assert c.usage["calls"] == 1 and c.usage["retries"] == 1
    assert c.usage["prompt_tokens"] == 3


def test_no_retry_on_400():
    c = make_client([Resp(400, text="bad request"), ok()])
    with pytest.raises(LLMError) as e:
        c.complete("s", "u")
    assert e.value.status == 400


def test_retry_exhaustion_raises():
    c = make_client([Resp(503, text="down")] * 3)
    with pytest.raises(LLMError):
        c.complete("s", "u")


def test_tool_loop_survives_executor_exception_and_bad_args():
    tool_resp = Resp(
        200,
        {
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {"id": "1", "function": {"name": "boom", "arguments": "not-json"}}
                        ]
                    }
                }
            ]
        },
    )
    final = Resp(200, {"choices": [{"message": {"content": "final"}}]})
    c = make_client([tool_resp, final])

    def bad_executor(name, args):
        raise RuntimeError("kaboom")

    text, transcript = c.run_tool_loop(
        "s", "u", [{"name": "boom", "input_schema": {}}], bad_executor
    )
    assert text == "final"
    assert "tool error" in transcript[0]["result"]
    assert transcript[0]["input"] == {}
