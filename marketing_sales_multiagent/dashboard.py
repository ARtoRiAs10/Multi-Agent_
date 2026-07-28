"""
Streamlit dashboard for the Marketing/Sales Multi-Agent System.

Run:
    python agents.py              # generates marketing_result.json
    streamlit run dashboard.py
"""

import json
import os
import subprocess
import streamlit as st
import pandas as pd
import plotly.express as px

st.set_page_config(page_title="Marketing/Sales Multi-Agent", layout="wide")
st.title("📣 Marketing/Sales Multi-Agent Dashboard")

RESULT_PATH = "marketing_result.json"

with st.sidebar:
    st.header("Run")
    if st.button("Run 3 demo scenarios"):
        with st.spinner("Qualifying leads, drafting outreach, negotiating..."):
            proc = subprocess.run(["python3", "agents.py"], capture_output=True, text=True)
        if proc.returncode != 0:
            st.error(proc.stderr[-2000:])
        else:
            st.success("Done.")

if not os.path.exists(RESULT_PATH):
    st.info("No marketing_result.json yet — click **Run 3 demo scenarios** in the sidebar, "
            "or run `python agents.py` from the command line first.")
    st.stop()

with open(RESULT_PATH) as f:
    leads = json.load(f)

stage_colors = {
    "disqualified": "#7f7f7f", "qualified": "#1f77b4", "outreach_sent": "#17becf",
    "negotiating": "#ff7f0e", "negotiating_in_guardrails": "#2ca02c", "human_handoff": "#d62728",
}

col1, col2, col3 = st.columns(3)
col1.metric("Leads processed", len(leads))
col2.metric("Human handoffs", sum(1 for l in leads if l["stage"] == "human_handoff"))
col3.metric("Avg score", f"{sum(l['score'] for l in leads)/len(leads):.0f}")

df = pd.DataFrame([{"lead_id": l["lead_id"], "score": l["score"], "stage": l["stage"]} for l in leads])
c1, c2 = st.columns(2)
with c1:
    fig = px.bar(df, x="lead_id", y="score", color="stage",
                 color_discrete_map=stage_colors, title="Lead score & final stage")
    st.plotly_chart(fig, use_container_width=True)
with c2:
    # funnel-style: how many leads reached each stage in the pipeline
    funnel_stages = ["new", "qualified", "outreach_sent", "negotiating", "human_handoff"]
    stage_reached = {s: 0 for s in funnel_stages}
    for l in leads:
        for h in l["history"]:
            s = h.get("stage_after")
            if s in stage_reached:
                stage_reached[s] += 1
    funnel_df = pd.DataFrame({"stage": list(stage_reached.keys()), "leads": list(stage_reached.values())})
    fig2 = px.funnel(funnel_df, x="leads", y="stage", title="Pipeline funnel (events per stage)")
    st.plotly_chart(fig2, use_container_width=True)

st.subheader("Lead detail")
for l in leads:
    with st.expander(f"{l['lead_id']} — stage: {l['stage']} (score {l['score']})"):
        st.write(f"**Score reasoning:** {l['score_reasoning']}")
        if l["outreach_email"]:
            st.text_area(f"Outreach email — {l['lead_id']}", l["outreach_email"], height=150)
        if l["negotiation_log"]:
            st.write("**Negotiation log:**")
            st.json(l["negotiation_log"])
        if l["handoff_reason"]:
            st.error(f"Handoff reason: {l['handoff_reason']}")
        st.write("**Audit trail:**")
        st.dataframe(pd.DataFrame(l["history"]), use_container_width=True, hide_index=True)
