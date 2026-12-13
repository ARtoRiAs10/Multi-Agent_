"""
Streamlit dashboard for the Investment Analysis Desk multi-agent system.

Run:
    python agents.py ACME              # generates investment_result.json
    streamlit run dashboard.py
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="Investment Desk", layout="wide")
st.title("📈 Investment Analysis Desk Dashboard")

BASE_DIR = Path(__file__).resolve().parent
RESULT_PATH = BASE_DIR / "investment_result.json"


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
    ticker = st.text_input("Ticker", value="ACME").strip().upper()
    if st.button("Run analysis"):
        if not re.fullmatch(r"[A-Z0-9.\-]{1,12}", ticker):
            st.error("Invalid ticker: use 1-12 chars A-Z 0-9 . -")
            st.stop()
        with st.spinner("Market Data -> Fundamentals -> Risk -> Portfolio Manager..."):
            try:
                proc = _run_agent(ticker)
            except subprocess.TimeoutExpired:
                st.error("Agent run timed out after 180s.")
                st.stop()
        if proc.returncode != 0:
            st.error(proc.stderr[-2000:])
        else:
            st.success("Done.")

if not RESULT_PATH.exists():
    st.info(
        "No investment_result.json yet — click **Run analysis** in the sidebar, "
        "or run `python agents.py ACME` from the command line first."
    )
    st.stop()

with RESULT_PATH.open() as f:
    data = json.load(f)

rec = data.get("recommendation", {})
st.subheader(f"Ticker: {data.get('ticker', '')}")
if data.get("mock_mode"):
    st.caption(
        "⚠️ Generated in MOCK mode (no OPENROUTER_API_KEY) — outputs are placeholders,"
        " not real model results."
    )

rec_colors = {"buy": "#2ca02c", "hold": "#ff7f0e", "sell": "#d62728"}
col1, col2, col3 = st.columns(3)
_rec_color = {"buy": "green", "sell": "red"}.get(rec.get("recommendation"), "orange")
col1.markdown(
    f"### Recommendation\n## :{_rec_color}[{str(rec.get('recommendation', '?')).upper()}]"
)
col2.metric("Conviction", rec.get("conviction", "n/a"))
col3.metric(
    "Computed volatility",
    f"{data['computed_volatility']:.4f}" if data.get("computed_volatility") is not None else "n/a",
)

st.info(rec.get("reasoning", ""))

c1, c2 = st.columns(2)
with c1:
    days = data.get("price_history", {}).get("days", [])
    df = pd.DataFrame(days)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["day"], y=df["close"], mode="lines+markers", name="Close price"))
    fig.update_layout(title="Price history", xaxis_title="Day", yaxis_title="Close price ($)")
    st.plotly_chart(fig, use_container_width=True)

    fig_vol = px.bar(df, x="day", y="volume", title="Trading volume")
    st.plotly_chart(fig_vol, use_container_width=True)

with c2:
    fin = data.get("financials", {})
    metrics = {k: v for k, v in fin.items() if k != "ticker"}
    fig2 = px.bar(x=list(metrics.keys()), y=list(metrics.values()), title="Fundamentals snapshot")
    fig2.update_xaxes(tickangle=30)
    st.plotly_chart(fig2, use_container_width=True)

st.subheader("Agent reasoning trail")
tabs = st.tabs(["Market Data", "Fundamentals", "Risk", "Message log"])
with tabs[0]:
    st.write(data.get("market_summary", ""))
with tabs[1]:
    st.write(data.get("fundamentals_summary", ""))
with tabs[2]:
    st.write(data.get("risk_summary", ""))
with tabs[3]:
    for m in data.get("message_log", []):
        st.write(f"**{m['sender']}** ({m['kind']}): {json.dumps(m['content'])[:300]}")
