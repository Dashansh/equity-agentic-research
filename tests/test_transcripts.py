import pytest

from src import transcripts


class Resp:
    def __init__(self, payload, status=200):
        self.payload, self.status_code, self.text = payload, status, ""

    def json(self):
        return self.payload


INDEX = [("AAPL", 2023, 1, "2023-02-01", "Apple Inc.", 0, 5, 0),
         ("AAPL", 2024, 3, "2024-08-01", "Apple Inc.", 0, 5, 1),
         ("AAPL", 2024, 1, "2024-02-01", "Apple Inc.", 0, 5, 2),
         ("MSFT", 2024, 1, "2024-04-25", "Microsoft", 0, 9, 0)]


@pytest.fixture
def indexed(conn, monkeypatch):
    monkeypatch.setattr(transcripts, "_index_file", lambda i, u: INDEX if i == 0 else [])
    transcripts.build_index(conn)
    return conn


def test_list_periods_sorted(indexed):
    ps = transcripts.list_periods("aapl", indexed)
    assert [(p["year"], p["quarter"]) for p in ps] == [(2024, 3), (2024, 1), (2023, 1)]


def test_list_periods_unknown_ticker(indexed):
    with pytest.raises(transcripts.TranscriptNotFound):
        transcripts.list_periods("ZZZZ", indexed)


def test_list_companies_popular_first(indexed):
    cos = transcripts.list_companies(indexed)
    assert cos[0][0] == "AAPL" and {c[0] for c in cos} == {"AAPL", "MSFT"}


def test_get_transcript_parquet_then_cached(indexed, monkeypatch):
    calls = []

    def fake_fetch(conn, sym, year, quarter):
        calls.append(1)
        transcripts._cache(conn, sym, year, quarter, "d", "Apple Inc.", "full text")
        conn.commit()
        return True

    monkeypatch.setattr(transcripts, "_fetch_from_parquet", fake_fetch)
    a = transcripts.get_transcript("AAPL", 2024, 3, indexed)
    b = transcripts.get_transcript("AAPL", 2024, 3, indexed)
    assert a["text"] == b["text"] == "full text" and b["cached"] and len(calls) == 1


def test_falls_back_to_filter_api(indexed, monkeypatch):
    def boom(*a):
        raise OSError("cdn down")

    row = {"row": {"symbol": "AAPL", "year": 2024, "quarter": 3, "date": "d", "company_name": "Apple",
                   "content": "from filter api"}}
    monkeypatch.setattr(transcripts, "_fetch_from_parquet", boom)
    monkeypatch.setattr(transcripts.requests, "get", lambda *a, **k: Resp({"rows": [row]}))
    assert transcripts.get_transcript("AAPL", 2024, 3, indexed)["text"] == "from filter api"


def test_both_sources_fail_raises_source_error(indexed, monkeypatch):
    def boom(*a):
        raise OSError("cdn down")

    monkeypatch.setattr(transcripts, "_fetch_from_parquet", boom)
    monkeypatch.setattr(transcripts.time, "sleep", lambda s: None)
    monkeypatch.setattr(transcripts.requests, "get", lambda *a, **k: Resp({}, status=503))
    with pytest.raises(transcripts.TranscriptSourceError):
        transcripts.get_transcript("AAPL", 2024, 3, indexed)


def test_not_found(indexed, monkeypatch):
    monkeypatch.setattr(transcripts, "_fetch_from_parquet", lambda *a: False)
    monkeypatch.setattr(transcripts.requests, "get", lambda *a, **k: Resp({"rows": []}))
    with pytest.raises(transcripts.TranscriptNotFound):
        transcripts.get_transcript("AAPL", 2030, 1, indexed)


def test_index_build_failure_is_source_error(conn, monkeypatch):
    def boom(i, u):
        raise OSError("no network")

    monkeypatch.setattr(transcripts, "_index_file", boom)
    with pytest.raises(transcripts.TranscriptSourceError):
        transcripts.build_index(conn)
