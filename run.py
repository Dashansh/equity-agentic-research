"""CLI: analyze a transcript file, or fetch one from the dataset by ticker/year/quarter.

  python run.py --ticker AAPL --year 2024 --quarter 4
  python run.py --transcript data/transcript.txt --ticker AAPL --period 2025Q4
"""
import argparse
import json
import sys
from pathlib import Path

from src import db
from src.config import DEFAULT_JUDGE_MODEL, DEFAULT_MODEL, MODELS
from src.pipeline import RunFailed, run_analysis
from src.transcripts import get_transcript


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ticker", required=True)
    p.add_argument("--transcript", help="Path to a local transcript .txt (otherwise fetched from the dataset)")
    p.add_argument("--year", type=int)
    p.add_argument("--quarter", help="Quarter number (1-4) when fetching, e.g. 4")
    p.add_argument("--period", help="Label for a local transcript, e.g. 2025Q4")
    p.add_argument("--model", default=DEFAULT_MODEL, choices=list(MODELS))
    p.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL, choices=list(MODELS) + ["none"])
    p.add_argument("--out", default="out.json")
    a = p.parse_args()

    conn = db.connect()
    if a.transcript:
        text = Path(a.transcript).read_text(encoding="utf-8", errors="ignore")
        period = a.period or (f"{a.year}Q{a.quarter}" if a.year and a.quarter else "unknown")
    else:
        if not (a.year and a.quarter):
            p.error("--year and --quarter are required when fetching from the dataset")
        q = int(str(a.quarter).upper().lstrip("Q"))
        text = get_transcript(a.ticker, a.year, q, conn)["text"]
        period = f"{a.year}Q{q}"

    judge = None if a.judge_model == "none" else a.judge_model
    try:
        res = run_analysis(ticker=a.ticker.upper(), period=period, transcript=text, model=a.model,
                           conn=conn, judge_model=judge, on_step=lambda s: print(f"  done: {s}"))
    except RunFailed as e:
        print(f"Run {e.run_id} failed: {e}", file=sys.stderr)
        sys.exit(1)

    run = db.get_run(conn, res["run_id"])
    packet = {**res["packet"], "_metrics": res["metrics"],
              "_run": {k: run[k] for k in ("run_id", "model", "total_cost_usd", "latency_ms",
                                           "total_input_tokens", "total_output_tokens")}}
    Path(a.out).write_text(json.dumps(packet, indent=2), encoding="utf-8")
    print(f"Wrote {a.out}  run={res['run_id']}  cost=${run['total_cost_usd']:.4f}  "
          f"latency={run['latency_ms'] / 1000:.1f}s")
    print("Metrics:", json.dumps(res["metrics"]))


if __name__ == "__main__":
    main()
