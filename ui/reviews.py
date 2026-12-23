import pandas as pd
import streamlit as st

from ui.common import get_conn

from src import db
from src.verify import claim_text

conn = get_conn()
st.title("Analyst Reviews")
st.caption("Accept/Reject decisions from the Analyze page. Rejected items are candidates for new eval cases.")

rows = db.review_rows(conn)
if not rows:
    st.info("No reviews yet. Use the Accept/Reject buttons on the Analyze page.")
    st.stop()

df = pd.DataFrame(rows)
df["accepted"] = df["decision"] == "accept"
df["claim"] = [claim_text(k, c) for k, c in zip(df["kind"], df["content"])]

k = st.columns(3)
k[0].metric("Items reviewed", len(df))
k[1].metric("Acceptance rate", f"{df['accepted'].mean():.0%}")
k[2].metric("Rejected", int((~df["accepted"]).sum()))

c1, c2 = st.columns(2)
with c1:
    st.markdown("**Acceptance by item type**")
    st.dataframe(df.groupby("kind")["accepted"].agg(["count", "mean"]).rename(
        columns={"mean": "acceptance"}), width="stretch",
        column_config={"acceptance": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1)})
with c2:
    st.markdown("**Do the automatic checks agree with the analyst?**")
    st.dataframe(df.groupby(df["support"].fillna("not judged"))["accepted"].agg(["count", "mean"]).rename(
        columns={"mean": "acceptance"}), width="stretch",
        column_config={"acceptance": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1)})
    st.caption("If judge-'unsupported' items are mostly rejected and 'supported' mostly accepted, "
               "the judge is a usable proxy for human review.")

st.markdown("**Rejected items**")
st.dataframe(df[~df["accepted"]][["reviewed_at", "ticker", "period", "model", "kind", "claim", "grounding",
                                  "support", "note"]], hide_index=True, width="stretch")
