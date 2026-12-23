import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import db  # noqa: E402

GROUNDING_BADGE = {
    "grounded": ":green-badge[quotes found]",
    "partial": ":orange-badge[some quotes not found]",
    "ungrounded": ":red-badge[quotes NOT in transcript]",
    "no_evidence": ":red-badge[no evidence]",
}
SUPPORT_BADGE = {
    "supported": ":green-badge[judge: supported]",
    "partial": ":orange-badge[judge: partial]",
    "unsupported": ":red-badge[judge: unsupported]",
    "missing": ":gray-badge[judge: no verdict]",
}
QUOTE_ICON = {"exact": "✅", "fuzzy": "🟡", "not_found": "❌"}


@st.cache_resource
def get_conn():
    return db.connect()


def fmt_usd(x) -> str:
    x = x or 0
    return f"${x:.4f}" if x < 1 else f"${x:,.2f}"


def fmt_s(ms) -> str:
    return f"{(ms or 0) / 1000:.1f}s"
