"""Fetch earnings-call transcripts from the public HF dataset, cached in SQLite.

Dataset: kurry/sp500_earnings_transcripts (MIT, ~33k transcripts, 685 companies, 2005-2025).

The dataset is 3.5GB of Parquet, so we never download it whole:
  1. Index (one time, ~1MB): read only the small metadata columns (symbol, year, quarter,
     date, company) from every row group using HTTP range requests. Stored in `periods`.
  2. Transcript: read the `content` column of the single row group that holds the
     requested call (~15MB), and cache that company's transcripts in `transcripts`.
The datasets-server /filter API is used only as a fallback (it is slow and returns 503s).
"""
from __future__ import annotations

import io
import logging
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from .db import now

log = logging.getLogger("equity.transcripts")

DATASET = "kurry/sp500_earnings_transcripts"
PARQUET_URLS = [
    f"https://huggingface.co/datasets/{DATASET}/resolve/refs%2Fconvert%2Fparquet/default/train/0000.parquet",
    f"https://huggingface.co/datasets/{DATASET}/resolve/refs%2Fconvert%2Fparquet/default/train/0001.parquet",
]
HF_FILTER_URL = "https://datasets-server.huggingface.co/filter"
TIMEOUT = 60
META_COLS = ["symbol", "year", "quarter", "date", "company_name"]

TICKERS: list[tuple[str, str]] = [
    ("AAPL", "Apple"), ("MSFT", "Microsoft"), ("NVDA", "NVIDIA"), ("AMZN", "Amazon"),
    ("GOOGL", "Alphabet"), ("META", "Meta Platforms"), ("TSLA", "Tesla"), ("AVGO", "Broadcom"),
    ("JPM", "JPMorgan Chase"), ("GS", "Goldman Sachs"), ("MS", "Morgan Stanley"), ("BAC", "Bank of America"),
    ("V", "Visa"), ("MA", "Mastercard"), ("JNJ", "Johnson & Johnson"), ("UNH", "UnitedHealth"),
    ("LLY", "Eli Lilly"), ("PFE", "Pfizer"), ("XOM", "Exxon Mobil"), ("CVX", "Chevron"),
    ("WMT", "Walmart"), ("COST", "Costco"), ("HD", "Home Depot"), ("KO", "Coca-Cola"),
    ("PEP", "PepsiCo"), ("NFLX", "Netflix"), ("ADBE", "Adobe"), ("CRM", "Salesforce"),
    ("INTC", "Intel"), ("AMD", "AMD"), ("ORCL", "Oracle"),
]


class TranscriptNotFound(LookupError):
    pass


class TranscriptSourceError(RuntimeError):
    pass


# ---------------------------------------------------------------- HTTP range file
class HttpRangeFile(io.RawIOBase):
    """Minimal seekable file over HTTP Range requests, enough for pyarrow.parquet."""

    def __init__(self, url: str, session: requests.Session | None = None):
        self.s = session or requests.Session()
        h = self.s.head(url, allow_redirects=True, timeout=TIMEOUT)
        h.raise_for_status()
        self.url, self.size, self.pos = h.url, int(h.headers["Content-Length"]), 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        if n <= 0:
            return b""
        for attempt in range(3):
            try:
                r = self.s.get(self.url, headers={"Range": f"bytes={self.pos}-{self.pos + n - 1}"},
                               timeout=TIMEOUT)
                r.raise_for_status()
                break
            except requests.RequestException:
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)
        self.pos += len(r.content)
        return r.content

    def readinto(self, b):
        d = self.read(len(b))
        b[: len(d)] = d
        return len(d)


def _open_parquet(url: str):
    import pyarrow.parquet as pq

    return pq.ParquetFile(HttpRangeFile(url))


# ---------------------------------------------------------------- index
def _index_file(file_idx: int, url: str) -> list[tuple]:
    import pyarrow.parquet as pq

    meta = _open_parquet(url).metadata

    def read_rg(rg: int) -> list[tuple]:
        pf = pq.ParquetFile(HttpRangeFile(url), metadata=meta)
        t = pf.read_row_group(rg, columns=META_COLS).to_pylist()
        return [(r["symbol"], r["year"], r["quarter"], r["date"], r["company_name"], file_idx, rg, i)
                for i, r in enumerate(t)]

    with ThreadPoolExecutor(max_workers=12) as ex:
        return [row for part in ex.map(read_rg, range(meta.num_row_groups)) for row in part]


def index_ready(conn) -> bool:
    return conn.execute("SELECT 1 FROM periods WHERE file_idx IS NOT NULL LIMIT 1").fetchone() is not None


def build_index(conn, force: bool = False) -> int:
    """One-time: index every (symbol, year, quarter) with its parquet location."""
    if index_ready(conn) and not force:
        return conn.execute("SELECT COUNT(*) FROM periods").fetchone()[0]
    t0 = time.perf_counter()
    try:
        rows = [r for i, u in enumerate(PARQUET_URLS) for r in _index_file(i, u)]
    except Exception as e:
        raise TranscriptSourceError(f"Could not build the transcript index from Hugging Face: {e}") from e
    conn.execute("DELETE FROM periods")
    conn.executemany(
        "INSERT OR REPLACE INTO periods (ticker, year, quarter, date, company, file_idx, row_group, row_in_group)"
        " VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    log.info("index_built", extra={"record": {"rows": len(rows), "seconds": round(time.perf_counter() - t0, 1)}})
    return len(rows)


def list_companies(conn) -> list[tuple[str, str]]:
    """(symbol, company name) for every company in the index, popular names first."""
    rows = conn.execute(
        "SELECT ticker, MAX(company) company, COUNT(*) n FROM periods GROUP BY ticker ORDER BY ticker").fetchall()
    names = {r["ticker"]: (r["company"] or "") for r in rows}
    popular = [(s, names.get(s) or n) for s, n in TICKERS if s in names]
    rest = [(s, names[s]) for s in sorted(names) if s not in dict(TICKERS)]
    return popular + rest


def _sym(ticker: str) -> str:
    return ticker.strip().upper().replace("'", "")


def list_periods(ticker: str, conn) -> list[dict]:
    """Available calls for a ticker, newest first."""
    build_index(conn)
    rows = conn.execute("SELECT year, quarter, date FROM periods WHERE ticker=? ORDER BY year DESC, quarter DESC",
                        (_sym(ticker),)).fetchall()
    if not rows:
        raise TranscriptNotFound(f"No transcripts found for ticker {_sym(ticker)!r} in the dataset.")
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- transcripts
def _cache(conn, sym, year, quarter, date, company, text):
    conn.execute(
        "INSERT OR REPLACE INTO transcripts (ticker, year, quarter, date, company, text, fetched_at)"
        " VALUES (?,?,?,?,?,?,?)", (sym, year, quarter, date, company, text, now()))


def _fetch_from_parquet(conn, sym: str, year: int, quarter: int) -> bool:
    loc = conn.execute("SELECT file_idx, row_group FROM periods WHERE ticker=? AND year=? AND quarter=?",
                       (sym, year, quarter)).fetchone()
    if not loc:
        return False
    pf = _open_parquet(PARQUET_URLS[loc["file_idx"]])
    t = pf.read_row_group(loc["row_group"], columns=META_COLS + ["content"]).to_pylist()
    hit = False
    for r in t:
        if r["symbol"] == sym:  # cache this company's calls from the same row group
            _cache(conn, r["symbol"], r["year"], r["quarter"], r["date"], r["company_name"], r["content"])
            hit = hit or (r["year"] == year and r["quarter"] == quarter)
    conn.commit()
    return hit


def _filter(where: str, length: int = 1, attempts: int = 3) -> dict:
    params = {"dataset": DATASET, "config": "default", "split": "train", "where": where, "offset": 0,
              "length": length}
    last = ""
    for i in range(attempts):
        try:
            r = requests.get(HF_FILTER_URL, params=params, timeout=TIMEOUT)
        except requests.RequestException as e:
            last = f"Could not reach Hugging Face: {e}"
        else:
            if r.status_code == 200:
                return r.json()
            last = f"Hugging Face returned HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code < 500 and r.status_code != 429:
                break
        log.warning("hf_filter_retry", extra={"record": {"attempt": i + 1, "error": last}})
        if i < attempts - 1:
            time.sleep(2 * (i + 1))
    raise TranscriptSourceError(last)


def _fetch_from_filter_api(conn, sym: str, year: int, quarter: int) -> bool:
    data = _filter(f"\"symbol\"='{sym}' AND \"year\"={int(year)} AND \"quarter\"={int(quarter)}")
    rows = [r["row"] for r in data.get("rows", [])]
    for r in rows:
        _cache(conn, r["symbol"], r["year"], r["quarter"], r.get("date"), r.get("company_name"), r["content"])
    conn.commit()
    return bool(rows)


def get_transcript(ticker: str, year: int, quarter: int, conn) -> dict:
    sym = _sym(ticker)
    q = "SELECT * FROM transcripts WHERE ticker=? AND year=? AND quarter=?"
    row = conn.execute(q, (sym, year, quarter)).fetchone()
    if row:
        return {"text": row["text"], "company": row["company"], "date": row["date"], "cached": True}

    found, err = False, None
    if index_ready(conn):
        try:
            found = _fetch_from_parquet(conn, sym, year, quarter)
        except Exception as e:  # fall back to the filter API
            err = e
            log.warning("parquet_fetch_failed", extra={"record": {"error": str(e)}})
    if not found:
        try:
            found = _fetch_from_filter_api(conn, sym, year, quarter)
        except TranscriptSourceError:
            if err:
                raise TranscriptSourceError(f"Both transcript sources failed. Parquet: {err}") from err
            raise
    if not found:
        raise TranscriptNotFound(f"No transcript for {sym} {year} Q{quarter}.")
    row = conn.execute(q, (sym, year, quarter)).fetchone()
    return {"text": row["text"], "company": row["company"], "date": row["date"], "cached": False}
