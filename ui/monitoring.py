import altair as alt
import pandas as pd
import streamlit as st

from ui.common import fmt_s, fmt_usd, get_conn

from src import db

conn = get_conn()
st.title("Runs & Monitoring")

runs = pd.DataFrame(db.list_runs(conn, limit=5000))
calls = pd.DataFrame(db.get_calls(conn))
if runs.empty:
    st.info("No runs yet.")
    st.stop()

scope = st.radio("Include", ["All runs", "UI/CLI runs only", "Eval runs only"], horizontal=True)
if scope == "UI/CLI runs only":
    runs = runs[runs["eval_run_id"].isna()]
elif scope == "Eval runs only":
    runs = runs[runs["eval_run_id"].notna()]
if not calls.empty:
    calls = calls[calls["run_id"].isin(runs["run_id"])]

done = runs[runs["status"] == "done"]
k = st.columns(6)
k[0].metric("Runs", len(runs))
k[1].metric("Success rate", f"{len(done) / len(runs):.0%}" if len(runs) else "–")
k[2].metric("Total spend", fmt_usd(runs["total_cost_usd"].sum()))
k[3].metric("Avg cost / run", fmt_usd(done["total_cost_usd"].mean()) if len(done) else "–")
k[4].metric("Latency p50 / p95",
            f"{fmt_s(done['latency_ms'].quantile(.5))} / {fmt_s(done['latency_ms'].quantile(.95))}" if len(done) else "–")
if not calls.empty:
    prompt = calls["input_tokens"].sum() + calls["cache_write_tokens"].sum() + calls["cache_read_tokens"].sum()
    k[5].metric("Prompt tokens from cache", f"{calls['cache_read_tokens'].sum() / prompt:.0%}" if prompt else "–")

if not calls.empty:
    ok = calls[calls["status"] == "ok"]
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Latency by step (ms)**")
        st.altair_chart(alt.Chart(ok).mark_boxplot(extent="min-max").encode(
            x=alt.X("step:N", sort=["signals", "risks", "catalysts", "synthesis", "judge", "fact_match"]),
            y=alt.Y("latency_ms:Q", title="ms"), color=alt.Color("model:N")), width="stretch")
    with c2:
        st.markdown("**Spend by step and model**")
        agg = ok.groupby(["step", "model"], as_index=False)["cost_usd"].sum()
        st.altair_chart(alt.Chart(agg).mark_bar().encode(
            x=alt.X("step:N"), y=alt.Y("cost_usd:Q", title="USD"), color="model:N", xOffset="model:N",
            tooltip=["step", "model", alt.Tooltip("cost_usd:Q", format="$.4f")]), width="stretch")

    st.markdown("**Cost per run over time**")
    d = done.copy()
    d["started_at"] = pd.to_datetime(d["started_at"])
    st.altair_chart(alt.Chart(d).mark_circle(size=70).encode(
        x="started_at:T", y=alt.Y("total_cost_usd:Q", title="USD"), color="model:N",
        tooltip=["ticker", "period", "model", alt.Tooltip("total_cost_usd:Q", format="$.4f"), "latency_ms"]),
        width="stretch")

st.markdown("**All runs**")
st.dataframe(runs[["started_at", "run_id", "ticker", "period", "model", "source", "status", "total_cost_usd",
                   "latency_ms", "total_input_tokens", "total_output_tokens", "transcript_chars", "error"]],
             hide_index=True, width="stretch",
             column_config={"total_cost_usd": st.column_config.NumberColumn("cost", format="$%.4f")})

errs = calls[calls["status"] == "error"] if not calls.empty else pd.DataFrame()
st.markdown(f"**Failed LLM calls ({len(errs)})**")
if errs.empty:
    st.caption("None.")
else:
    st.dataframe(errs[["created_at", "run_id", "step", "model", "latency_ms", "error", "request_id"]],
                 hide_index=True, width="stretch")
