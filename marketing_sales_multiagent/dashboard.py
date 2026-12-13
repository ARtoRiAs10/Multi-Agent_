"""
Streamlit dashboard for the Marketing/Sales Multi-Agent System.

Run:
    python agents.py              # generates marketing_result.json
    streamlit run dashboard.py
"""

import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title="Marketing/Sales Multi-Agent", layout="wide")
st.title("📣 Marketing/Sales Multi-Agent Dashboard")

BASE_DIR = Path(__file__).resolve().parent
RESULT_PATH = BASE_DIR / "marketing_result.json"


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
    if st.button("Run 3 demo scenarios"):
        with st.spinner("Qualifying leads, drafting outreach, negotiating..."):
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
        "No marketing_result.json yet — click **Run 3 demo scenarios** in the sidebar, "
        "or run `python agents.py` from the command line first."
    )
    st.stop()

with RESULT_PATH.open() as f:
    leads = json.load(f)

stage_colors = {
    "disqualified": "#7f7f7f",
    "qualified": "#1f77b4",
    "outreach_sent": "#17becf",
    "negotiating": "#ff7f0e",
    "negotiating_in_guardrails": "#2ca02c",
    "human_handoff": "#d62728",
}

col1, col2, col3 = st.columns(3)
col1.metric("Leads processed", len(leads))
col2.metric("Human handoffs", sum(1 for lead in leads if lead["stage"] == "human_handoff"))
col3.metric(
    "Avg score",
    f"{sum(lead['score'] for lead in leads) / len(leads):.0f}" if leads else "n/a",
)

df = pd.DataFrame(
    [{"lead_id": lead["lead_id"], "score": lead["score"], "stage": lead["stage"]} for lead in leads]
)
c1, c2 = st.columns(2)
with c1:
    fig = px.bar(
        df,
        x="lead_id",
        y="score",
        color="stage",
        color_discrete_map=stage_colors,
        title="Lead score & final stage",
    )
    st.plotly_chart(fig, use_container_width=True)
with c2:
    # funnel-style: how many leads reached each stage in the pipeline
    funnel_stages = ["new", "qualified", "outreach_sent", "negotiating", "human_handoff"]
    stage_reached = {s: 0 for s in funnel_stages}
    for lead in leads:
        for h in lead["history"]:
            s = h.get("stage_after")
            if s in stage_reached:
                stage_reached[s] += 1
    funnel_df = pd.DataFrame(
        {"stage": list(stage_reached.keys()), "leads": list(stage_reached.values())}
    )
    fig2 = px.funnel(funnel_df, x="leads", y="stage", title="Pipeline funnel (events per stage)")
    st.plotly_chart(fig2, use_container_width=True)

st.subheader("Lead detail")
for lead in leads:
    with st.expander(f"{lead['lead_id']} — stage: {lead['stage']} (score {lead['score']})"):
        st.write(f"**Score reasoning:** {lead['score_reasoning']}")
        if lead["outreach_email"]:
            st.text_area(f"Outreach email — {lead['lead_id']}", lead["outreach_email"], height=150)
        if lead["negotiation_log"]:
            st.write("**Negotiation log:**")
            st.json(lead["negotiation_log"])
        if lead["handoff_reason"]:
            st.error(f"Handoff reason: {lead['handoff_reason']}")
        st.write("**Audit trail:**")
        st.dataframe(pd.DataFrame(lead["history"]), use_container_width=True, hide_index=True)
