from conftest import StubLLM, load_project_module

m = load_project_module("feature_dev_multiagent")


def test_plan_validation_filters_bad_and_caps():
    raw = [{"id": "t1", "title": "A", "spec": "s"}, {"id": "bad"}, "junk", None]
    out = m._validate_subtasks(raw, "fallback req")
    assert out == [{"id": "t1", "title": "A", "spec": "s"}]
    assert m._validate_subtasks(None, "fb")[0]["spec"] == "fb"


def test_mock_coder_returns_runnable_stub_not_prose():
    code = m.code_subtask(StubLLM(mock=True), "some spec")
    compile(code, "<mock>", "exec")
    assert "def solution" in code


def test_write_and_run_tests_executes_with_scrubbed_env(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "super-secret-for-test")
    llm = StubLLM(
        complete_result=(
            "def test_impl():\n"
            "    assert add(2, 3) == 5\n"
            "def test_env_is_scrubbed():\n"
            "    import os; assert 'OPENROUTER_API_KEY' not in os.environ\n"
        )
    )
    result = m.write_and_run_tests(llm, "add", "def add(a, b):\n    return a + b\n")
    assert result["passed"], result["output"]


def test_reviewer_can_never_approve_failing_tests():
    llm = StubLLM(complete_result='{"approved": true, "feedback": "looks great"}')
    review = m.review_subtask(llm, "spec", "code", {"passed": False, "output": "FAIL"})
    assert review["approved"] is False
