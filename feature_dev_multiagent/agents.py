"""
Multi-Agent Automated Feature Development System
==================================================
Four roles collaborating via explicit message passing:
  - Planner: decomposes a feature request into ordered subtasks
  - Coder:   implements each subtask as a Python function + docstring
  - Tester:  writes pytest-style unit tests AND actually executes them
  - Reviewer: critiques code quality, approves or sends back to Coder with feedback

Termination condition: for a subtask, loop Coder -> Tester -> Reviewer until
(tests pass AND reviewer approves) or max_iterations reached.

Run:
    export OPENROUTER_API_KEY=sk-or-v1-...   # optional, omit for mock mode (free key: https://openrouter.ai/keys)
    python agents.py
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from llm_client import LLMClient, extract_json_value

# SECURITY: this demo executes LLM-generated code. It runs in a subprocess
# with a scrubbed environment (no OPENROUTER_API_KEY etc.), a temp cwd and
# a short timeout, but that is NOT a sandbox (no OS-level isolation).
# Never expose this to untrusted users / never run it on a public server
# without a real sandbox (container/gVisor/Firecracker). Set
# FEATURE_DEV_ALLOW_CODE_EXECUTION=0 to disable execution entirely.
ALLOW_CODE_EXECUTION = os.environ.get("FEATURE_DEV_ALLOW_CODE_EXECUTION", "1") != "0"
TEST_TIMEOUT_S = float(os.environ.get("FEATURE_DEV_TEST_TIMEOUT_S", "10"))


# ---------------------------------------------------------------------------
# Message bus: a simple append-only log all agents write to / read from.
# In a distributed setting this would be a queue (SQS/Kafka) or pub/sub topic;
# here it's an in-memory list, but every agent only interacts through
# post_message / get_thread, so swapping the backend is a one-file change.
# ---------------------------------------------------------------------------


@dataclass
class Message:
    sender: str
    subtask_id: str
    kind: str  # plan | code | test_result | review
    content: dict


class MessageBus:
    def __init__(self):
        self.log: list = []

    def post(self, msg: Message):
        self.log.append(msg)

    def thread(self, subtask_id: str):
        return [m for m in self.log if m.subtask_id == subtask_id]


# ---------------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------------

PLANNER_SYSTEM = """You are the Planner agent. Decompose the feature request into 2-4 small,
independently-implementable subtasks. Each subtask should be a single Python
function. Respond with ONLY a JSON array of objects: {"id": "task_1",
"title": "...", "spec": "clear spec of the function's name, signature, and behavior"}."""


def _validate_subtasks(raw, feature_request: str) -> list[dict]:
    """Keep only well-formed subtasks; cap count (untrusted model output)."""
    out = []
    if isinstance(raw, list):
        for t in raw[:10]:
            if isinstance(t, dict) and all(
                isinstance(t.get(k), str) and t[k].strip() for k in ("id", "title", "spec")
            ):
                out.append({"id": t["id"], "title": t["title"], "spec": t["spec"]})
    return out or [{"id": "task_1", "title": "Implement feature", "spec": feature_request}]


def plan_feature(llm: LLMClient, feature_request: str):
    text = llm.complete(PLANNER_SYSTEM, feature_request, max_tokens=800)
    return _validate_subtasks(extract_json_value(text), feature_request)


# ---------------------------------------------------------------------------
# Coder
# ---------------------------------------------------------------------------

CODER_SYSTEM = """You are the Coder agent. Implement the given subtask spec as a single,
self-contained Python function (no external dependencies beyond the standard
library). If you are given reviewer feedback or failing test output, fix the
code accordingly. Respond with ONLY the Python code, no markdown fences, no
explanation."""


def code_subtask(llm: LLMClient, spec: str, feedback: str = "") -> str:
    user = f"Spec:\n{spec}"
    if feedback:
        user += f"\n\nFeedback to address:\n{feedback}"
    code = llm.complete(CODER_SYSTEM, user, max_tokens=800)
    code = re.sub(r"^```(python)?|```$", "", code.strip(), flags=re.MULTILINE).strip()
    if getattr(llm, "mock", False):
        # Mock `complete()` returns prose, not code; emitting it as code made
        # every mock run fail with SyntaxError. Use an explicit stub instead.
        code = (
            "def solution(*args, **kwargs):\n"
            "    raise NotImplementedError("
            "        'mock mode placeholder: set OPENROUTER_API_KEY for real code generation')\n"
        )
    return code


# ---------------------------------------------------------------------------
# Tester — writes tests via LLM, then ACTUALLY RUNS them in a subprocess
# ---------------------------------------------------------------------------

TESTER_SYSTEM = """You are the Tester agent. Given a function's spec and its implementation,
write 3-6 pytest-style test functions (using plain `assert`, no pytest import
needed) that exercise normal cases, edge cases, and error cases. Respond with
ONLY Python code defining test functions named test_*, no markdown fences."""


def write_and_run_tests(llm: LLMClient, spec: str, code: str):
    user = f"Spec:\n{spec}\n\nImplementation:\n{code}"
    test_code = llm.complete(TESTER_SYSTEM, user, max_tokens=800)
    test_code = re.sub(r"^```(python)?|```$", "", test_code.strip(), flags=re.MULTILINE).strip()
    if getattr(llm, "mock", False):
        test_code = "def test_placeholder():\n    assert True  # mock-mode placeholder test\n"

    full_source = code + "\n\n" + test_code + "\n\n" + _RUNNER_TAIL

    if not ALLOW_CODE_EXECUTION:
        return {
            "passed": False,
            "output": "code execution disabled (FEATURE_DEV_ALLOW_CODE_EXECUTION=0)",
            "test_code": test_code,
        }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write(full_source)
        path = f.name
    # Scrubbed env: generated code must never inherit secrets (API keys etc.).
    safe_env = {k: v for k, v in os.environ.items() if k in ("PATH", "SystemRoot", "TEMP", "TMP")}
    safe_env["PYTHONHASHSEED"] = "0"
    try:
        proc = subprocess.run(
            [sys.executable, path],
            capture_output=True,
            text=True,
            timeout=TEST_TIMEOUT_S,
            cwd=tempfile.gettempdir(),
            env=safe_env,
            shell=False,
        )
        passed = proc.returncode == 0
        output = proc.stdout + proc.stderr
    except subprocess.TimeoutExpired:
        passed, output = False, f"Execution timed out after {TEST_TIMEOUT_S}s"
    except Exception as e:
        passed, output = False, f"Execution error: {e}"
    finally:
        Path(path).unlink(missing_ok=True)

    return {"passed": passed, "output": output.strip()[-2000:], "test_code": test_code}


_RUNNER_TAIL = """
import sys, traceback
if __name__ == "__main__":
    fails = []
    tests = [
        (name, obj)
        for name, obj in list(globals().items())
        if name.startswith("test_") and callable(obj)
    ]
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception:
            fails.append(name)
            print(f"FAIL {name}")
            traceback.print_exc()
    if fails:
        sys.exit(1)
    sys.exit(0)
"""


# ---------------------------------------------------------------------------
# Reviewer
# ---------------------------------------------------------------------------

REVIEWER_SYSTEM = """You are the Reviewer agent. Review the implementation and test results for
code quality: clarity, correctness, edge-case handling, and reasonable style.
Test results are provided — if tests failed, you should NOT approve.
Respond with ONLY JSON: {"approved": true/false, "feedback": "specific, actionable feedback "
"(empty string if approved)"}."""


def review_subtask(llm: LLMClient, spec: str, code: str, test_result: dict):
    user = (
        f"Spec:\n{spec}\n\nImplementation:\n{code}\n\n"
        f"Test result: {'PASSED' if test_result['passed'] else 'FAILED'}\n"
        f"Test output:\n{test_result['output']}"
    )
    text = llm.complete(REVIEWER_SYSTEM, user, max_tokens=500)
    review = extract_json_value(text)
    if not isinstance(review, dict) or not isinstance(review.get("approved"), bool):
        return {
            "approved": bool(test_result["passed"]),
            "feedback": "" if test_result["passed"] else "Tests failing.",
        }
    # A reviewer may never approve code whose tests failed.
    return {
        "approved": bool(review["approved"] and test_result["passed"]),
        "feedback": str(review.get("feedback") or ""),
    }


# ---------------------------------------------------------------------------
# Orchestration: Planner -> per-subtask (Coder <-> Tester <-> Reviewer) loop
# ---------------------------------------------------------------------------


def run_feature_development(
    feature_request: str, max_iterations: int = 3, llm: LLMClient | None = None
):
    max_iterations = max(1, min(10, int(max_iterations)))
    llm = llm or LLMClient()
    bus = MessageBus()

    subtasks = plan_feature(llm, feature_request)
    print(f"[Planner] {len(subtasks)} subtasks:")
    for t in subtasks:
        print(f"  - {t['id']}: {t['title']}")
        bus.post(Message("Planner", t["id"], "plan", t))

    results = []
    for task in subtasks:
        print(f"\n=== {task['id']}: {task['title']} ===")
        feedback = ""
        final_state = None
        iteration_history = []

        for i in range(1, max_iterations + 1):
            print(f"  [iteration {i}]")

            code = code_subtask(llm, task["spec"], feedback)
            bus.post(Message("Coder", task["id"], "code", {"code": code, "iteration": i}))
            print(f"  [Coder] wrote {len(code.splitlines())} lines")

            test_result = write_and_run_tests(llm, task["spec"], code)
            bus.post(Message("Tester", task["id"], "test_result", test_result))
            print(f"  [Tester] tests {'PASSED' if test_result['passed'] else 'FAILED'}")

            review = review_subtask(llm, task["spec"], code, test_result)
            bus.post(Message("Reviewer", task["id"], "review", review))
            print(
                f"  [Reviewer] approved={review['approved']}"
                + (f", feedback={review['feedback']}" if review.get("feedback") else "")
            )

            final_state = {
                "code": code,
                "test_result": test_result,
                "review": review,
                "iteration": i,
            }
            iteration_history.append(
                {
                    "iteration": i,
                    "tests_passed": test_result["passed"],
                    "approved": review.get("approved", False),
                    "code_lines": len(code.splitlines()),
                    "feedback": review.get("feedback", ""),
                }
            )

            if test_result["passed"] and review.get("approved"):
                print(f"  [DONE] {task['id']} passed tests and was approved.")
                break

            feedback = (review.get("feedback") or "") + (
                "\nFailing test output:\n" + test_result["output"]
                if not test_result["passed"]
                else ""
            )
        else:
            print(f"  [STOPPED] {task['id']} did not converge after {max_iterations} iterations.")

        results.append(
            {"task": task, "final_state": final_state, "iteration_history": iteration_history}
        )

    return results, bus


DEFAULT_FEATURE_REQUEST = (
    "Add a function that validates a US phone number string and normalizes it "
    "to E.164 format (+1XXXXXXXXXX), raising ValueError for invalid input."
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Multi-agent feature development demo")
    parser.add_argument("--feature-request", default=DEFAULT_FEATURE_REQUEST)
    parser.add_argument("--max-iterations", type=int, default=3)
    parser.add_argument(
        "--output", default=str(Path(__file__).with_name("feature_dev_result.json"))
    )
    args = parser.parse_args(argv)
    feature_request = args.feature_request
    _llm = LLMClient()
    results, bus = run_feature_development(
        feature_request, max_iterations=args.max_iterations, llm=_llm
    )

    print("\n" + "=" * 70)
    print("FINAL SUMMARY")
    summary = []
    for r in results:
        t = r["task"]
        fs = r["final_state"]
        converged = bool(fs and fs["test_result"]["passed"] and fs["review"]["approved"])
        status = "CONVERGED" if converged else "UNRESOLVED"
        iters = fs["iteration"] if fs else 0
        print(f"- {t['id']} ({t['title']}): {status} after {iters} iteration(s)")
        summary.append(
            {
                "id": t["id"],
                "title": t["title"],
                "spec": t["spec"],
                "converged": converged,
                "iterations_used": iters,
                "final_code": fs["code"] if fs else "",
                "iteration_history": r["iteration_history"],
            }
        )

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mock_mode": _llm.mock,
        "model": _llm.model,
        "feature_request": feature_request,
        "tasks": summary,
    }
    Path(args.output).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\n[saved] {args.output} (used by dashboard.py)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
