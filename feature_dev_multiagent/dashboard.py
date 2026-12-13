"""
Streamlit dashboard for the Multi-Agent Feature Development System.

Run:
    python agents.py              # generates feature_dev_result.json
    streamlit run dashboard.py
"""

import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title="Feature Dev Multi-Agent", layout="wide")
st.title("🤖 Multi-Agent Feature Development Dashboard")

BASE_DIR = Path(__file__).resolve().parent
RESULT_PATH = BASE_DIR / "feature_dev_result.json"


def _run_agent(*args: str) -> subprocess.CompletedProcess:
    """Run the sibling agent CLI (list argv, no shell) with a timeout."""
    return subprocess.run(
        [sys.executable, str(BASE_DIR / "agents.py"), *args],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=BASE_DIR,
    )


with st.sidebar:
    st.header("Run")
    if st.button("Run Planner -> Coder -> Tester -> Reviewer"):
        with st.spinner("Developing feature (this executes real generated code)..."):
            try:
                proc = _run_agent()
            except subprocess.TimeoutExpired:
                st.error("Agent run timed out after 180s.")
                st.stop()
        if proc.returncode != 0:
            st.error(proc.stderr[-2000:])
        else:
            st.success("Done.")

if not RESULT_PATH.exists():
    st.info(
        "No feature_dev_result.json yet — click **Run** in the sidebar, "
        "or run `python agents.py` from the command line first."
    )
    st.stop()

with RESULT_PATH.open() as f:
    data = json.load(f)

if data.get("mock_mode"):
    st.caption(
        "⚠️ Generated in MOCK mode (no OPENROUTER_API_KEY) — outputs are placeholders,"
        " not real model results."
    )
st.subheader(f"Feature request: {data.get('feature_request', '')}")

tasks = data.get("tasks", [])
col1, col2, col3 = st.columns(3)
col1.metric("Subtasks", len(tasks))
col2.metric("Converged", sum(1 for t in tasks if t["converged"]))
col3.metric(
    "Avg iterations",
    f"{sum(t['iterations_used'] for t in tasks) / len(tasks):.1f}" if tasks else "0",
)

# Iteration convergence chart: one line per task, tests_passed/approved over iterations
rows = []
for t in tasks:
    for h in t["iteration_history"]:
        rows.append(
            {
                "task": t["id"],
                "iteration": h["iteration"],
                "tests_passed": h["tests_passed"],
                "approved": h["approved"],
                "state": "converged"
                if (h["tests_passed"] and h["approved"])
                else ("tests_passed_only" if h["tests_passed"] else "failed"),
            }
        )
df = pd.DataFrame(rows)
if not df.empty:
    fig = px.scatter(
        df,
        x="iteration",
        y="task",
        color="state",
        symbol="state",
        color_discrete_map={
            "converged": "#2ca02c",
            "tests_passed_only": "#ff7f0e",
            "failed": "#d62728",
        },
        title="Iteration convergence per subtask (Coder -> Tester -> Reviewer loop)",
        height=120 + 60 * len(tasks),
    )
    fig.update_traces(marker=dict(size=16))
    st.plotly_chart(fig, use_container_width=True)

st.subheader("Subtask detail")
for t in tasks:
    icon = "✅" if t["converged"] else "⚠️"
    with st.expander(f"{icon} {t['id']}: {t['title']} ({t['iterations_used']} iteration(s))"):
        st.write(f"**Spec:** {t['spec']}")
        hist_df = pd.DataFrame(t["iteration_history"])
        st.dataframe(hist_df, use_container_width=True, hide_index=True)
        st.code(t["final_code"], language="python")
