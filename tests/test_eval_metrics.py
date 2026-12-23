import math

from evals.generate_cases import missing_phrases
from evals.metrics import GoldMatch, MatchOutput, TrapCheck, fact_recall, percentile, trap_hits
from evals.run import summarize


def _match(gold_hits, trap_items):
    return MatchOutput(gold=[GoldMatch(gold_id=f"G{i}", matched_items=h) for i, h in enumerate(gold_hits, 1)],
                       traps=[TrapCheck(trap_id=f"T{i}", asserted_by_items=t) for i, t in enumerate(trap_items, 1)])


def test_fact_recall():
    assert fact_recall(_match([[1], [], [3, 4], []], []), 4) == 0.5


def test_fact_recall_counts_missing_gold_ids_as_misses():
    m = MatchOutput(gold=[GoldMatch(gold_id="G1", matched_items=[2])], traps=[])
    assert fact_recall(m, 5) == 0.2


def test_trap_hits():
    assert trap_hits(_match([], [[], [2], [5, 6]])) == 2


def test_percentile_nearest_rank():
    xs = [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000]
    assert percentile(xs, 50) == 500
    assert percentile(xs, 95) == 1000
    assert math.isnan(percentile([], 50))


def test_summarize_excludes_failed_runs_from_quality_means():
    results = [
        {"status": "done", "metrics": {"grounding_rate": 1.0, "support_rate": 0.5, "unsupported_rate": 0.1,
                                       "items": 10, "cost": 0.01, "latency_ms": 1000}},
        {"status": "failed", "metrics": {"success": 0}},
    ]
    s = summarize(results)
    assert s["success_rate"] == 0.5 and s["grounding_rate"] == 1.0 and s["cases"] == 2


def test_missing_phrases_case_insensitive():
    spec = {"gold": [{"phrase": "Revenue grew 5%"}], "traps": [{"phrase": "no buyback"}]}
    assert missing_phrases(spec, "revenue grew 5% and that's it") == ["no buyback"]
