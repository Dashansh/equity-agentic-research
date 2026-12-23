"""Eval runner.

    python -m evals.run --models claude-haiku-5-5 claude-sonnet-5-5 --set all
    python -m evals.run --models claude-haiku-5-5 --prompt-versions v1 v2 --set planted

For each (model, prompt version): runs the full pipeline on every case, then scores it.
The judge and the fact matcher use a FIXED model (Sonnet 5.5) so that the measuring
instrument doesn't change when the model under test changes.
Results go to SQLite (eval_runs / eval_results) and a markdown report in evals/reports/.
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from evals.metrics import fact_recall, match_facts, mean, percentile, trap_hits
from evals.specs import REAL_CASES
from src import db
from src.config import MATCHER_MODEL, MODELS
from src.llm import LLMClient
from src.pipeline import RunFailed, run_analysis
from src.transcripts import get_transcript

CASES_DIR = Path(__file__).parent / "cases"
REPORTS_DIR = Path(__file__).parent / "reports"
EVAL_JUDGE_MODEL = MATCHER_MODEL


def load_cases(which: str, conn) -> list[dict]:
    cases = []
    if which in ("planted", "all"):
        for f in sorted(CASES_DIR.glob("planted_*.json")):
            cases.append({**json.loads(f.read_text(encoding="utf-8")), "set": "planted"})
    if which in ("real", "all"):
        for rc in REAL_CASES:
            t = get_transcript(rc["ticker"], rc["year"], rc["quarter"], conn)
            cases.append({"id": rc["id"], "ticker": rc["ticker"], "period": f"{rc['year']}Q{rc['quarter']}",
                          "transcript": t["text"], "set": "real"})
    return cases


def run_case(case: dict, model: str, prompt_version: str, eval_run_id: str) -> dict:
    conn = db.connect()  # one connection per worker thread
    failures, metrics, run_id = [], {}, None
    try:
        res = run_analysis(ticker=case["ticker"], period=case["period"], transcript=case["transcript"],
                           model=model, conn=conn, judge_model=EVAL_JUDGE_MODEL, source="eval",
                           eval_run_id=eval_run_id, prompt_version=prompt_version)
    except RunFailed as e:
        db.save_eval_result(conn, eval_run_id, case["id"], e.run_id, "failed", {"success": 0},
                            [{"type": "run_failed", "detail": str(e)}])
        return {"case": case, "status": "failed", "metrics": {"success": 0}}

    run_id, items, m = res["run_id"], res["items"], res["metrics"]
    run = db.get_run(conn, run_id)
    calls = db.get_calls(conn, run_id)
    pipeline_cost = sum(c["cost_usd"] for c in calls if c["step"] != "judge")
    metrics = {
        "success": 1, "items": m["items"], "grounding_rate": m["grounding_rate"],
        "support_rate": m.get("support_rate"),
        "unsupported_rate": (m.get("unsupported_items", 0) / m["items"]) if m["items"] else 0.0,
        "cost": round(pipeline_cost, 6),  # the model under test only
        "judge_cost": round(run["total_cost_usd"] - pipeline_cost, 6),
        "latency_ms": run["latency_ms"],
        "retries": sum(1 for c in calls if c["step"].endswith(":retry")),
    }
    for it in items:
        if it["grounding"] != "grounded":
            bad = [q["quote"] for q in it["quotes"] if q["status"] == "not_found"]
            failures.append({"type": "ungrounded_quote", "detail": f"{it['kind']}: {bad or 'no evidence'}"})
        if it.get("support") == "unsupported":
            failures.append({"type": "unsupported_claim",
                             "detail": f"{it['kind']}: {it['content'].get('name') or it['content'].get('description')}"
                                       f" — {it.get('support_reason')}"})

    if case["set"] == "planted":
        matcher = LLMClient(sink=lambda rec: db.log_call(conn, run_id, rec))
        match = match_facts(matcher, MATCHER_MODEL, items, case["gold"], case["traps"])
        metrics["fact_recall"] = fact_recall(match, len(case["gold"]))
        metrics["trap_hits"] = trap_hits(match)
        by_id = {g.gold_id: g for g in match.gold}
        for i, g in enumerate(case["gold"], 1):
            if not by_id.get(f"G{i}") or not by_id[f"G{i}"].matched_items:
                failures.append({"type": "missed_fact", "detail": f"[{g['kind']}] {g['fact']}"})
        for i, t in enumerate(case["traps"], 1):
            tc = next((x for x in match.traps if x.trap_id == f"T{i}"), None)
            if tc and tc.asserted_by_items:
                failures.append({"type": "trap_asserted", "detail": f"{t['fact']} (items {tc.asserted_by_items})"})
        metrics["eval_cost"] = sum(c["cost_usd"] for c in db.get_calls(conn, run_id))  # incl. judge + matcher

    db.save_eval_result(conn, eval_run_id, case["id"], run_id, "done", metrics, failures)
    return {"case": case, "status": "done", "metrics": metrics, "failures": failures}


def summarize(results: list[dict]) -> dict:
    ok = [r["metrics"] for r in results if r["status"] == "done"]
    s = {
        "cases": len(results), "success_rate": len(ok) / len(results) if results else 0,
        "grounding_rate": mean([m["grounding_rate"] for m in ok]),
        "support_rate": mean([m["support_rate"] for m in ok]),
        "unsupported_rate": mean([m["unsupported_rate"] for m in ok]),
        "items_per_case": mean([m["items"] for m in ok]),
        "cost_per_case": mean([m["cost"] for m in ok]),
        "retries": sum(m.get("retries", 0) for m in ok),
        "latency_p50_s": percentile([m["latency_ms"] for m in ok], 50) / 1000 if ok else None,
        "latency_p95_s": percentile([m["latency_ms"] for m in ok], 95) / 1000 if ok else None,
    }
    planted = [m for m in ok if "fact_recall" in m]
    if planted:
        s["fact_recall"] = mean([m["fact_recall"] for m in planted])
        s["trap_hits"] = sum(m["trap_hits"] for m in planted)
    s["total_cost"] = sum(m.get("eval_cost", m["cost"] + m.get("judge_cost", 0)) for m in ok)
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in s.items()}


def write_report(rows: list[dict], path: Path) -> None:
    cols = ["model", "prompt", "set", "cases", "success_rate", "fact_recall", "trap_hits", "grounding_rate",
            "support_rate", "unsupported_rate", "items_per_case", "cost_per_case", "retries", "latency_p50_s",
            "latency_p95_s", "total_cost"]
    lines = [f"# Eval report — {datetime.now():%Y-%m-%d %H:%M}", "",
             f"Judge and fact matcher: `{EVAL_JUDGE_MODEL}` (fixed across runs). "
             "`cost_per_case` is the pipeline under test only; `total_cost` includes judge and matcher.", "",
             "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    lines += ["", "## Failures", ""]
    for r in rows:
        lines.append(f"### {r['model']} · {r['prompt']} · {r['set']}")
        for res in r["_results"]:
            for f in res.get("failures", []) or ([{"type": "run_failed", "detail": ""}] if res["status"] != "done" else []):
                lines.append(f"- `{res['case']['id']}` **{f['type']}**: {f['detail']}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["claude-haiku-5-5"], choices=list(MODELS))
    ap.add_argument("--prompt-versions", nargs="+", default=["v2"])
    ap.add_argument("--set", default="all", choices=["planted", "real", "all"])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--label", default="")
    a = ap.parse_args()

    conn = db.connect()
    cases = load_cases(a.set, conn)
    print(f"{len(cases)} cases")
    rows = []
    for model in a.models:
        for pv in a.prompt_versions:
            for set_name in sorted({c["set"] for c in cases}):
                subset = [c for c in cases if c["set"] == set_name]
                eid = db.create_eval_run(conn, model, set_name, a.label, prompt_version=pv)
                print(f"\n== {model} · prompt {pv} · {set_name} ({len(subset)} cases) -> {eid}")
                with ThreadPoolExecutor(max_workers=a.workers) as ex:
                    results = list(ex.map(lambda c: run_case(c, model, pv, eid), subset))
                for r in results:
                    m = r["metrics"]
                    print(f"  {r['case']['id']:<22} {r['status']:<6} "
                          f"recall={m.get('fact_recall', '-')} ground={m.get('grounding_rate', '-')} "
                          f"support={m.get('support_rate', '-')} cost={m.get('cost', '-')}")
                summary = {"prompt_version": pv, **summarize(results)}
                db.finish_eval_run(conn, eid, summary)
                print("  summary:", json.dumps(summary))
                rows.append({"model": model, "prompt": pv, "set": set_name, **summary, "_results": results})
    REPORTS_DIR.mkdir(exist_ok=True)
    out = REPORTS_DIR / f"{datetime.now():%Y%m%d-%H%M}.md"
    write_report(rows, out)
    print(f"\nReport: {out}")


if __name__ == "__main__":
    main()
