"""One entry point used by the CLI, the UI and the eval runner."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

from . import db
from .agents import DEFAULT_PROMPT_VERSION
from .config import DEFAULT_JUDGE_MODEL
from .graph import build_graph
from .llm import LLMClient
from .logging_setup import setup_logging

log = logging.getLogger("equity.pipeline")

STEP_LABELS = {
    "ingest": "Validated full transcript",
    "signals": "Extracted signals and summary",
    "risks": "Extracted risks",
    "catalysts": "Extracted catalysts",
    "synthesis": "Synthesized research packet",
    "verify": "Checked quotes and claim support",
}


@dataclass
class RunContext:
    llm: object
    model: str
    judge_model: str | None
    prompt_version: str = DEFAULT_PROMPT_VERSION


class RunFailed(RuntimeError):
    def __init__(self, run_id: str, message: str):
        super().__init__(message)
        self.run_id = run_id


_GRAPH = None


def _graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph()
    return _GRAPH


def run_analysis(*, ticker: str, period: str, transcript: str, model: str, conn,
                 llm=None, judge_model: str | None = DEFAULT_JUDGE_MODEL,
                 on_step: Callable[[str], None] | None = None, source: str = "cli",
                 eval_run_id: str | None = None, prompt_version: str = DEFAULT_PROMPT_VERSION) -> dict:
    setup_logging()
    run_id = db.create_run(conn, ticker, period, model, source, len(transcript or ""), eval_run_id,
                           prompt_version=prompt_version)
    if llm is None:
        llm = LLMClient()
    # Route this run's call records to the DB.
    llm.sink = lambda rec: db.log_call(conn, run_id, rec)

    state = {"ctx": RunContext(llm, model, judge_model, prompt_version), "ticker": ticker,
             "quarter": period, "transcript_text": transcript}
    final: dict = {}
    log.info("run_start", extra={"record": {"run_id": run_id, "ticker": ticker, "period": period, "model": model}})
    try:
        for update in _graph().stream(state, stream_mode="updates"):
            for node, out in update.items():
                if out:
                    final.update(out)
                if on_step:
                    on_step(node)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        db.finish_run(conn, run_id, "failed", error=msg)
        log.error("run_failed", extra={"record": {"run_id": run_id, "error": msg}})
        raise RunFailed(run_id, msg) from e

    packet, items, metrics = final["final_packet"], final.get("items", []), final.get("metrics", {})
    item_ids = db.save_items(conn, run_id, items)
    for it, iid in zip(items, item_ids):
        it["id"] = iid
    db.finish_run(conn, run_id, "done", packet=packet, metrics=metrics)
    log.info("run_done", extra={"record": {"run_id": run_id, **metrics}})
    return {"run_id": run_id, "packet": packet, "items": items, "metrics": metrics}
