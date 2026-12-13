import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load_project_module(project: str, filename: str = "agents.py"):
    """Load a project's agents.py under a unique name with its dir on sys.path."""
    proj_dir = ROOT / project
    sys.path.insert(0, str(proj_dir))
    name = f"{project}_{Path(filename).stem}"
    spec = importlib.util.spec_from_file_location(name, proj_dir / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class StubLLM:
    """Deterministic LLM stand-in: no network, no API key."""

    def __init__(self, complete_result="", mock=False, tool_handler=None):
        self._complete = complete_result
        self.mock = mock
        self.model = "stub-model"
        self._tool_handler = tool_handler

    def complete(self, system, user, max_tokens=1500):
        return self._complete(user) if callable(self._complete) else self._complete

    def run_tool_loop(self, system, user, tools, tool_executor, max_turns=8, max_tokens=2000):
        if self._tool_handler:
            return self._tool_handler(tools, tool_executor)
        return self._complete if isinstance(self._complete, str) else "", []
