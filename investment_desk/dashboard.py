"""
Streamlit dashboard for the Investment Analysis Desk multi-agent system.

Run:
    python agents.py ACME              # generates investment_result.json
    streamlit run dashboard.py
"""

import json
import os
import subprocess
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px

st.set_page_config(page_title="Investment Desk", layout="wide")
st.title("📈 Investment Analysis Desk Dashboard")

RESULT_PATH = "investment_result.json"

with st.sidebar:
    st.header("Run")
    ticker = st.text_input("Ticker", value="ACME")
    if st.button("Run analysis"):
        with st.spinner("Market Data -> Fundamentals -> Risk -> Portfolio Manager..."):
            proc = subprocess.run(["python3", "agents.py", ticker], capture_output=True, text=True)
        if proc.returncode != 0:
            st.error(proc.stderr[-2000:])
        else:
            st.success("Done.")

if not os.path.exists(RESULT_PATH):
    st.info("No investment_result.json yet — click **Run analysis** in the sidebar, "
            "or run `python agents.py ACME` from the command line first.")
    st.stop()

with open(RESULT_PATH) as f:
    data = json.load(f)

rec = data["recommendation"]
st.subheader(f"Ticker: {data['ticker']}")

rec_colors = {"buy": "#2ca02c", "hold": "#ff7f0e", "sell": "#d62728"}
col1, col2, col3 = st.columns(3)
col1.markdown(f"### Recommendation\n## :{'green' if rec['recommendation']=='buy' else ('orange' if rec['recommendation']=='hold' else 'red')}[{rec['recommendation'].upper()}]")
col2.metric("Conviction", rec["conviction"])
col3.metric("Computed volatility", f"{data['computed_volatility']:.4f}" if data.get("computed_volatility") is not None else "n/a")

st.info(rec["reasoning"])

c1, c2 = st.columns(2)
with c1:
    days = data["price_history"]["days"]
    df = pd.DataFrame(days)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["day"], y=df["close"], mode="lines+markers", name="Close price"))
    fig.update_layout(title="Price history", xaxis_title="Day", yaxis_title="Close price ($)")
    st.plotly_chart(fig, use_container_width=True)

    fig_vol = px.bar(df, x="day", y="volume", title="Trading volume")
    st.plotly_chart(fig_vol, use_container_width=True)

with c2:
    fin = data["financials"]
    metrics = {k: v for k, v in fin.items() if k != "ticker"}
    fig2 = px.bar(x=list(metrics.keys()), y=list(metrics.values()), title="Fundamentals snapshot")
    fig2.update_xaxes(tickangle=30)
    st.plotly_chart(fig2, use_container_width=True)

st.subheader("Agent reasoning trail")
tabs = st.tabs(["Market Data", "Fundamentals", "Risk", "Message log"])
with tabs[0]:
    st.write(data["market_summary"])
with tabs[1]:
    st.write(data["fundamentals_summary"])
with tabs[2]:
    st.write(data["risk_summary"])
with tabs[3]:
    for m in data["message_log"]:
        st.write(f"**{m['sender']}** ({m['kind']}): {json.dumps(m['content'])[:300]}")
