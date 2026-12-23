"""SQLite storage for transcripts, runs, LLM calls, items, reviews and evals."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS transcripts (
    ticker TEXT NOT NULL,
    year INTEGER NOT NULL,
    quarter INTEGER NOT NULL,
    date TEXT,
    company TEXT,
    text TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (ticker, year, quarter)
);
CREATE TABLE IF NOT EXISTS periods (
    ticker TEXT NOT NULL,
    year INTEGER NOT NULL,
    quarter INTEGER NOT NULL,
    date TEXT,
    company TEXT,
    file_idx INTEGER,
    row_group INTEGER,
    row_in_group INTEGER,
    PRIMARY KEY (ticker, year, quarter)
);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    ticker TEXT,
    period TEXT,
    model TEXT,
    source TEXT,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    transcript_chars INTEGER,
    total_cost_usd REAL DEFAULT 0,
    total_input_tokens INTEGER DEFAULT 0,
    total_output_tokens INTEGER DEFAULT 0,
    latency_ms INTEGER,
    metrics TEXT,
    packet TEXT,
    error TEXT,
    eval_run_id TEXT,
    prompt_version TEXT
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    step TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cache_write_tokens INTEGER,
    cache_read_tokens INTEGER,
    cost_usd REAL,
    latency_ms INTEGER,
    status TEXT NOT NULL,
    error TEXT,
    request_id TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    content TEXT NOT NULL,
    grounding TEXT,
    support TEXT,
    support_reason TEXT
);
CREATE TABLE IF NOT EXISTS reviews (
    item_id INTEGER PRIMARY KEY,
    decision TEXT NOT NULL,
    note TEXT,
    reviewed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS eval_runs (
    eval_run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    model TEXT NOT NULL,
    case_set TEXT NOT NULL,
    label TEXT,
    summary TEXT
);
CREATE TABLE IF NOT EXISTS eval_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    eval_run_id TEXT NOT NULL,
    case_id TEXT NOT NULL,
    run_id TEXT,
    status TEXT NOT NULL,
    metrics TEXT,
    failures TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn) -> None:
    """Add columns introduced after a DB was first created."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(runs)")}
    if "prompt_version" not in cols:
        conn.execute("ALTER TABLE runs ADD COLUMN prompt_version TEXT")
    ecols = {r[1] for r in conn.execute("PRAGMA table_info(eval_runs)")}
    if "prompt_version" not in ecols:
        conn.execute("ALTER TABLE eval_runs ADD COLUMN prompt_version TEXT")
    conn.commit()


# ---------------------------------------------------------------- runs
def create_run(conn, ticker: str, period: str, model: str, source: str,
               transcript_chars: int = 0, eval_run_id: str | None = None,
               prompt_version: str | None = None) -> str:
    run_id = uuid.uuid4().hex[:12]
    conn.execute(
        "INSERT INTO runs (run_id, ticker, period, model, source, status, started_at,"
        " transcript_chars, eval_run_id, prompt_version) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (run_id, ticker, period, model, source, "running", now(), transcript_chars, eval_run_id, prompt_version),
    )
    conn.commit()
    return run_id


def finish_run(conn, run_id: str, status: str, packet: dict | None = None,
               error: str | None = None, metrics: dict | None = None) -> None:
    totals = conn.execute(
        "SELECT COALESCE(SUM(cost_usd),0) c, COALESCE(SUM(input_tokens+cache_write_tokens+cache_read_tokens),0) i,"
        " COALESCE(SUM(output_tokens),0) o FROM llm_calls WHERE run_id=?",
        (run_id,),
    ).fetchone()
    started = conn.execute("SELECT started_at FROM runs WHERE run_id=?", (run_id,)).fetchone()
    latency = None
    if started:
        latency = int((datetime.now(timezone.utc) - datetime.fromisoformat(started[0])).total_seconds() * 1000)
    conn.execute(
        "UPDATE runs SET status=?, finished_at=?, packet=?, error=?, metrics=?, total_cost_usd=?,"
        " total_input_tokens=?, total_output_tokens=?, latency_ms=? WHERE run_id=?",
        (
            status, now(),
            json.dumps(packet) if packet is not None else None,
            error,
            json.dumps(metrics) if metrics is not None else None,
            totals["c"], totals["i"], totals["o"], latency, run_id,
        ),
    )
    conn.commit()


def log_call(conn, run_id: str | None, rec) -> None:
    conn.execute(
        "INSERT INTO llm_calls (run_id, step, model, input_tokens, output_tokens, cache_write_tokens,"
        " cache_read_tokens, cost_usd, latency_ms, status, error, request_id, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            run_id, rec.step, rec.model, rec.input_tokens, rec.output_tokens, rec.cache_write_tokens,
            rec.cache_read_tokens, rec.cost_usd, rec.latency_ms, rec.status, rec.error, rec.request_id, now(),
        ),
    )
    conn.commit()


def save_items(conn, run_id: str, items: list[dict]) -> list[int]:
    ids = []
    for it in items:
        cur = conn.execute(
            "INSERT INTO items (run_id, kind, content, grounding, support, support_reason) VALUES (?,?,?,?,?,?)",
            (run_id, it["kind"], json.dumps(it["content"]), it.get("grounding"),
             it.get("support"), it.get("support_reason")),
        )
        ids.append(cur.lastrowid)
    conn.commit()
    return ids


def save_review(conn, item_id: int, decision: str, note: str = "") -> None:
    if decision not in ("accept", "reject"):
        raise ValueError(f"bad decision {decision!r}")
    conn.execute(
        "INSERT INTO reviews (item_id, decision, note, reviewed_at) VALUES (?,?,?,?)"
        " ON CONFLICT(item_id) DO UPDATE SET decision=excluded.decision, note=excluded.note,"
        " reviewed_at=excluded.reviewed_at",
        (item_id, decision, note, now()),
    )
    conn.commit()


# ---------------------------------------------------------------- queries
def _rows(cur) -> list[dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def get_run(conn, run_id: str) -> dict | None:
    r = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    for k in ("packet", "metrics"):
        d[k] = json.loads(d[k]) if d[k] else None
    return d


def list_runs(conn, limit: int = 500, include_eval: bool = True) -> list[dict]:
    q = "SELECT * FROM runs"
    if not include_eval:
        q += " WHERE eval_run_id IS NULL"
    q += " ORDER BY started_at DESC LIMIT ?"
    return _rows(conn.execute(q, (limit,)))


def get_calls(conn, run_id: str | None = None) -> list[dict]:
    if run_id:
        return _rows(conn.execute("SELECT * FROM llm_calls WHERE run_id=? ORDER BY id", (run_id,)))
    return _rows(conn.execute("SELECT * FROM llm_calls ORDER BY id"))


def get_items(conn, run_id: str) -> list[dict]:
    rows = _rows(conn.execute(
        "SELECT i.*, r.decision, r.note FROM items i LEFT JOIN reviews r ON r.item_id=i.id"
        " WHERE i.run_id=? ORDER BY i.id", (run_id,)))
    for r in rows:
        r["content"] = json.loads(r["content"])
    return rows


def review_rows(conn) -> list[dict]:
    rows = _rows(conn.execute(
        "SELECT r.*, i.kind, i.content, i.grounding, i.support, i.run_id, ru.ticker, ru.period, ru.model"
        " FROM reviews r JOIN items i ON i.id=r.item_id JOIN runs ru ON ru.run_id=i.run_id"
        " ORDER BY r.reviewed_at DESC"))
    for r in rows:
        r["content"] = json.loads(r["content"])
    return rows


# ---------------------------------------------------------------- evals
def create_eval_run(conn, model: str, case_set: str, label: str = "", prompt_version: str = "") -> str:
    eid = "eval_" + uuid.uuid4().hex[:8]
    conn.execute(
        "INSERT INTO eval_runs (eval_run_id, created_at, model, case_set, label, prompt_version)"
        " VALUES (?,?,?,?,?,?)",
        (eid, now(), model, case_set, label, prompt_version),
    )
    conn.commit()
    return eid


def save_eval_result(conn, eval_run_id: str, case_id: str, run_id: str | None, status: str,
                     metrics: dict, failures: list) -> None:
    conn.execute(
        "INSERT INTO eval_results (eval_run_id, case_id, run_id, status, metrics, failures) VALUES (?,?,?,?,?,?)",
        (eval_run_id, case_id, run_id, status, json.dumps(metrics), json.dumps(failures)),
    )
    conn.commit()


def finish_eval_run(conn, eval_run_id: str, summary: dict) -> None:
    conn.execute("UPDATE eval_runs SET summary=? WHERE eval_run_id=?", (json.dumps(summary), eval_run_id))
    conn.commit()


def list_eval_runs(conn) -> list[dict]:
    rows = _rows(conn.execute("SELECT * FROM eval_runs ORDER BY created_at DESC"))
    for r in rows:
        r["summary"] = json.loads(r["summary"]) if r["summary"] else None
    return rows


def get_eval_results(conn, eval_run_id: str) -> list[dict]:
    rows = _rows(conn.execute("SELECT * FROM eval_results WHERE eval_run_id=? ORDER BY id", (eval_run_id,)))
    for r in rows:
        r["metrics"] = json.loads(r["metrics"]) if r["metrics"] else {}
        r["failures"] = json.loads(r["failures"]) if r["failures"] else []
    return rows
