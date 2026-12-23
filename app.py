"""Streamlit entry point:  streamlit run app.py"""
import streamlit as st

st.set_page_config(page_title="Equity Research Copilot", page_icon="📈", layout="wide")

pages = [
    st.Page("ui/analyze.py", title="Analyze", icon="🔎", default=True),
    st.Page("ui/monitoring.py", title="Runs & Monitoring", icon="📊"),
    st.Page("ui/evals.py", title="Evals", icon="🧪"),
    st.Page("ui/reviews.py", title="Analyst Reviews", icon="✅"),
]
st.navigation(pages).run()
