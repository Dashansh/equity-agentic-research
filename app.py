"""Streamlit entry point:  streamlit run app.py"""
import os

import streamlit as st

st.set_page_config(page_title="Equity Research Copilot", page_icon="📈", layout="wide")

pages = [
    st.Page("ui/analyze.py", title="Analyze", icon="🔎", default=True),
    st.Page("ui/monitoring.py", title="Runs & Monitoring", icon="📊"),
    st.Page("ui/evals.py", title="Evals", icon="🧪"),
    st.Page("ui/reviews.py", title="Analyst Reviews", icon="✅"),
]
# Which build is running: the git commit baked into the image by CI ("local" when run from source).
st.sidebar.caption(f"Version: {os.environ.get('APP_VERSION', 'local')[:7]}")

st.navigation(pages).run()
