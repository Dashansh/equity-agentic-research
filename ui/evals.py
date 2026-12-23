import pandas as pd
import streamlit as st

from ui.common import get_conn

from src import db

conn = get_conn()
st.title("Evals")
st.caption("Run with `python -m evals.run --models claude-haiku-5-5 claude-sonnet-5-5`. "
           "Planted-fact cases have known answers; real cases are scored with label-free checks.")

evals = db.list_eval_runs(conn)
if not evals:
    st.info("No eval runs yet.")
    st.stop()

PCT = ["fact_recall", "grounding_rate", "support_rate", "unsupported_rate", "success_rate"]
running = [e for e in evals if not e["summary"]]
evals = [e for e in evals if e["summary"]]
if running:
    st.info(f"{len(running)} eval run(s) in progress: " + ", ".join(f"{e['model']} · {e['case_set']}" for e in running))
if not evals:
    st.stop()
rows = []
for e in evals:
    s = e["summary"] or {}
    rows.append({"eval_run_id": e["eval_run_id"], "created_at": e["created_at"], "model": e["model"],
                 "prompt": e.get("prompt_version") or s.get("prompt_version"), "set": e["case_set"],
                 "label": e["label"], **{k: v for k, v in s.items() if k != "prompt_version"}})
df = pd.DataFrame(rows)
cfg = {c: st.column_config.NumberColumn(format="percent") for c in PCT if c in df}
cfg.update({"cost_per_case": st.column_config.NumberColumn(format="$%.4f"),
            "total_cost": st.column_config.NumberColumn(format="$%.4f")})
st.markdown("**Eval runs**")
st.dataframe(df, hide_index=True, width="stretch", column_config=cfg)

import altair as alt  # noqa: E402

latest = df.sort_values("created_at").groupby(["model", "prompt", "set"], as_index=False).last()
metric_cols = [c for c in ["fact_recall", "grounding_rate", "support_rate", "unsupported_rate"] if c in latest]
if metric_cols:
    long = latest.melt(id_vars=["model", "prompt", "set"], value_vars=metric_cols, var_name="metric").dropna()
    long["metric"] = long["metric"].str.replace("_rate", "").str.replace("_", " ")
    long["config"] = long["model"].str.replace("claude-", "") + " · " + long["prompt"].fillna("")
    st.markdown("**Latest run per configuration**")
    st.altair_chart(alt.Chart(long).mark_bar().encode(
        x=alt.X("metric:N", title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("value:Q", axis=alt.Axis(format="%"), title=None),
        color=alt.Color("config:N", title="model · prompt"), xOffset="config:N",
        column=alt.Column("set:N", title=None),
        tooltip=["config", "set", "metric", alt.Tooltip("value:Q", format=".0%")]))

with st.expander("What the metrics mean"):
    st.markdown(
        "- **fact_recall**: share of planted gold facts the pipeline found (planted set only; matched by an LLM matcher).\n"
        "- **grounding_rate**: share of items whose quotes all appear in the transcript (deterministic string match).\n"
        "- **support_rate / unsupported_rate**: judge verdicts on whether quotes back each claim.\n"
        "- **success_rate**: runs that finished with a valid packet.\n"
        "- **latency p50/p95, cost_per_case**: from the per-call log.")

pick = st.selectbox("Drill into an eval run", df["eval_run_id"],
                    format_func=lambda i: f"{i}  ·  {df.set_index('eval_run_id').loc[i, 'model']}  ·  "
                                          f"{df.set_index('eval_run_id').loc[i, 'set']}")
res = db.get_eval_results(conn, pick)
if res:
    flat = pd.DataFrame([{"case_id": r["case_id"], "status": r["status"], "run_id": r["run_id"], **r["metrics"],
                          "failures": len(r["failures"])} for r in res])
    st.dataframe(flat, hide_index=True, width="stretch",
                 column_config={c: st.column_config.NumberColumn(format="percent") for c in PCT if c in flat})
    st.markdown("**Failures**")
    any_fail = False
    for r in res:
        for f in r["failures"]:
            any_fail = True
            st.markdown(f"- `{r['case_id']}` **{f.get('type')}**: {f.get('detail')}")
    if not any_fail:
        st.caption("No failures recorded.")
