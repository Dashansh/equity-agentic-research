import pandas as pd
import streamlit as st

from ui.common import (GROUNDING_BADGE, QUOTE_ICON, SUPPORT_BADGE, fmt_s, fmt_usd, get_conn)

from src import db
from src.config import DEFAULT_MODEL, MODELS
from src.pipeline import STEP_LABELS, RunFailed, run_analysis
from src.transcripts import (TranscriptNotFound, TranscriptSourceError, build_index, get_transcript,
                             index_ready, list_companies, list_periods)
from src.verify import claim_text

conn = get_conn()
st.title("Earnings Call Research Copilot")
st.caption("Pick a company and quarter. The pipeline reads the full transcript, extracts signals, risks "
           "and catalysts with evidence quotes, then checks every quote against the transcript.")

# ------------------------------------------------------------------ inputs
if not index_ready(conn):
    with st.spinner("First launch: indexing 33k transcripts from Hugging Face (metadata only, ~20s)…"):
        try:
            build_index(conn)
        except TranscriptSourceError as e:
            st.error(str(e))
            st.stop()

companies = list_companies(conn)
c1, c2, c3 = st.columns([2, 2, 2])
with c1:
    ticker = st.selectbox("Company (type to search 685 companies)", [s for s, _ in companies],
                          format_func=lambda s: f"{s} — {dict(companies).get(s) or ''}")

periods, period_error = [], None
if ticker:
    try:
        periods = list_periods(ticker, conn)
    except (TranscriptNotFound, TranscriptSourceError) as e:
        period_error = str(e)

with c2:
    if period_error:
        st.selectbox("Quarter", [], disabled=True)
    else:
        period = st.selectbox(
            "Quarter", periods,
            format_func=lambda p: f"{p['year']} Q{p['quarter']}  ({(p.get('date') or '')[:10]})",
            disabled=not periods)
with c3:
    model = st.selectbox("Model", list(MODELS), index=list(MODELS).index(DEFAULT_MODEL),
                         format_func=lambda m: MODELS[m]["label"])
    use_judge = st.toggle("Run claim-support judge", value=True,
                          help="Extra LLM call that checks whether each item's quotes support its claim.")

if period_error:
    st.error(period_error)

run_clicked = st.button("Run analysis", type="primary", disabled=not (ticker and periods))

# ------------------------------------------------------------------ run
if run_clicked:
    label = f"{period['year']}Q{period['quarter']}"
    with st.status(f"Analyzing {ticker} {label} with {MODELS[model]['label']}…", expanded=True) as status:
        try:
            st.write("Fetching transcript…")
            tr = get_transcript(ticker, period["year"], period["quarter"], conn)
            st.write(f"Transcript: {len(tr['text']):,} characters (processing all of it)"
                     + (" — from local cache" if tr["cached"] else ""))
            res = run_analysis(ticker=ticker, period=label, transcript=tr["text"], model=model, conn=conn,
                               judge_model=model if use_judge else None, source="ui",
                               on_step=lambda s: st.write(f"✓ {STEP_LABELS.get(s, s)}"))
            st.session_state["run_id"] = res["run_id"]
            status.update(label=f"Done: {ticker} {label}", state="complete", expanded=False)
        except RunFailed as e:
            st.session_state["run_id"] = e.run_id
            status.update(label="Run failed", state="error")
            st.error(f"Run failed: {e}")
        except (TranscriptNotFound, TranscriptSourceError) as e:
            status.update(label="Could not load transcript", state="error")
            st.error(str(e))

# ------------------------------------------------------------------ past runs
recent = db.list_runs(conn, limit=50, include_eval=False)
if recent:
    ids = [r["run_id"] for r in recent]
    cur = st.session_state.get("run_id")
    with st.expander("Open a previous run"):
        pick = st.selectbox(
            "Run", ids, index=ids.index(cur) if cur in ids else 0,
            format_func=lambda i: next(f"{r['started_at'][:16]}  {r['ticker']} {r['period']}  "
                                       f"{r['model']}  [{r['status']}]" for r in recent if r["run_id"] == i))
        if st.button("Open"):
            st.session_state["run_id"] = pick
            st.rerun()

run_id = st.session_state.get("run_id")
if not run_id:
    st.info("Run an analysis to see results here.")
    st.stop()

run = db.get_run(conn, run_id)
if not run:
    st.stop()

st.divider()
st.subheader(f"{run['ticker']} {run['period']} · {run['model']}")
m = run.get("metrics") or {}
k = st.columns(6)
k[0].metric("Status", run["status"])
k[1].metric("Cost", fmt_usd(run["total_cost_usd"]))
k[2].metric("Latency", fmt_s(run["latency_ms"]))
k[3].metric("Tokens in / out", f"{run['total_input_tokens']:,} / {run['total_output_tokens']:,}")
k[4].metric("Quotes grounded", f"{m.get('grounding_rate', 0):.0%}" if m else "–")
k[5].metric("Judge: supported", f"{m['support_rate']:.0%}" if "support_rate" in m else "–")

if run["status"] == "failed":
    st.error(run["error"])

calls = db.get_calls(conn, run_id)
with st.expander("Per-step cost and latency", expanded=run["status"] == "failed"):
    if calls:
        df = pd.DataFrame(calls)[["step", "model", "status", "latency_ms", "input_tokens", "cache_write_tokens",
                                  "cache_read_tokens", "output_tokens", "cost_usd", "error"]]
        st.dataframe(df, hide_index=True, width="stretch",
                     column_config={"cost_usd": st.column_config.NumberColumn(format="$%.5f")})
        st.caption("cache_read_tokens > 0 means the transcript was served from the prompt cache "
                   "(billed at 10% of the input rate).")

packet = run.get("packet")
if not packet:
    st.stop()

st.markdown("#### Summary")
st.write(packet["summary"])
st.markdown("#### Trade hypothesis")
st.write(packet["trade_hypothesis"])
st.caption(f"Model's overall confidence: {packet['overall_confidence']:.2f}")


def _review(item_id: int, decision: str):
    db.save_review(conn, item_id, decision)


items = db.get_items(conn, run_id)
tabs = st.tabs([f"Signals ({sum(i['kind'] == 'signal' for i in items)})",
                f"Risks ({sum(i['kind'] == 'risk' for i in items)})",
                f"Catalysts ({sum(i['kind'] == 'catalyst' for i in items)})"])
for tab, kind in zip(tabs, ["signal", "risk", "catalyst"]):
    with tab:
        for it in [i for i in items if i["kind"] == kind]:
            c = it["content"]
            with st.container(border=True):
                left, right = st.columns([5, 1])
                with left:
                    st.markdown(f"**{claim_text(kind, c)}**  ·  confidence {c.get('confidence', 0):.2f}")
                    badges = GROUNDING_BADGE.get(it["grounding"], "")
                    if it.get("support"):
                        badges += " " + SUPPORT_BADGE.get(it["support"], "")
                    st.markdown(badges)
                    checks = {q["quote"]: q for q in c.get("_quote_checks", [])}
                    for ev in c.get("evidence", []):
                        chk = checks.get(ev["quote"], {})
                        icon = QUOTE_ICON.get(chk.get("status"), "")
                        st.markdown(f"> {icon} “{ev['quote']}”")
                        st.caption(ev.get("reason", ""))
                    if it.get("support_reason"):
                        st.caption(f"Judge: {it['support_reason']}")
                with right:
                    if it.get("decision"):
                        st.markdown("✅ Accepted" if it["decision"] == "accept" else "❌ Rejected")
                    st.button("Accept", key=f"a{it['id']}", on_click=_review, args=(it["id"], "accept"),
                              width="stretch")
                    st.button("Reject", key=f"r{it['id']}", on_click=_review, args=(it["id"], "reject"),
                              width="stretch")
