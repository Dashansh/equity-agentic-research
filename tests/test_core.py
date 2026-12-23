import pytest

from src import db
from src.config import cost_usd
from src.grounding import check_quote, ground_item
from src.llm import CallRecord, LLMClient, LLMError
from src.pipeline import RunFailed, run_analysis

from .conftest import TRANSCRIPT, FakeLLM

# ------------------------------------------------------------------ cost
def test_cost_haiku():
    # 50K in @ $0.10/MTok + 50K out @ $0.50/MTok (under the 100K long-prompt threshold)
    assert cost_usd("claude-haiku-5-5", 50_000, 50_000) == pytest.approx(0.03)


def test_cost_cache_read_is_tenth_of_input():
    assert cost_usd("claude-sonnet-5-5", 0, 0, cache_read_tokens=1_000_000) == pytest.approx(0.20)


def test_cost_haiku_long_prompt_rate():
    # 150K-token prompt crosses Haiku's 100K threshold -> $0.50/MTok input
    assert cost_usd("claude-haiku-5-5", 150_000, 0) == pytest.approx(0.075)


# ------------------------------------------------------------------ db
def test_run_lifecycle(conn):
    rid = db.create_run(conn, "AAPL", "2024Q4", "claude-haiku-5-5", "test")
    db.log_call(conn, rid, CallRecord(step="signals", model="claude-haiku-5-5", input_tokens=10,
                                      output_tokens=5, cost_usd=0.01))
    db.finish_run(conn, rid, "done", packet={"a": 1}, metrics={"m": 1})
    run = db.get_run(conn, rid)
    assert run["status"] == "done" and run["packet"] == {"a": 1}
    assert run["total_cost_usd"] == pytest.approx(0.01)


def test_review_upsert(conn):
    rid = db.create_run(conn, "AAPL", "2024Q4", "m", "test")
    (iid,) = db.save_items(conn, rid, [{"kind": "signal", "content": {"name": "x"}}])
    db.save_review(conn, iid, "accept")
    db.save_review(conn, iid, "reject", "wrong")
    rows = conn.execute("SELECT * FROM reviews").fetchall()
    assert len(rows) == 1 and rows[0]["decision"] == "reject"


# ------------------------------------------------------------------ llm
def test_llm_records_error():
    class Boom:
        class messages:
            @staticmethod
            def parse(**kw):
                raise ConnectionError("network down")

    seen = []
    client = LLMClient(sink=seen.append, sdk=Boom())
    with pytest.raises(LLMError):
        client.call("signals", "claude-haiku-5-5", [], "hi", object)
    assert seen[0].status == "error" and "network down" in seen[0].error


def test_call_tool_retries_once_on_invalid_output():
    from types import SimpleNamespace as NS

    from src.schemas import RisksOut

    good = {"risks": [{"category": "FX", "description": "d", "severity": "low", "confidence": 0.5,
                       "evidence": [{"quote": "q", "reason": "r"}]}]}
    bad = {"risks": [{**good["risks"][0], "evidence": {"quote": "q", "reason": "r"}}]}  # object, not list
    usage = NS(input_tokens=10, output_tokens=5, cache_creation_input_tokens=0, cache_read_input_tokens=0)
    replies = [bad, good]

    class SDK:
        class messages:
            @staticmethod
            def create(**kw):
                block = NS(type="tool_use", name="submit_risks", input=replies.pop(0))
                return NS(content=[block], usage=usage, stop_reason="tool_use")

    seen = []
    client = LLMClient(sink=seen.append, sdk=SDK())
    out, rec = client.call_tool("risks", "claude-haiku-5-5", [], "u", [], "submit_risks", RisksOut)
    assert out.risks[0].category == "FX"
    assert [r.status for r in seen] == ["error", "ok"] and seen[1].step == "risks:retry"


def test_agent_tools_are_strict():
    from src.agents import TOOLS

    def objects(s):
        if isinstance(s, dict):
            if s.get("type") == "object" and "properties" in s:
                yield s
            for v in s.values():
                yield from objects(v)
        elif isinstance(s, list):
            for v in s:
                yield from objects(v)

    for t in TOOLS:
        assert t["strict"] is True
        for o in objects(t["input_schema"]):
            assert o["additionalProperties"] is False and set(o["required"]) == set(o["properties"])


# ------------------------------------------------------------------ grounding
def test_exact():
    assert check_quote("raising full-year guidance to $4.20", TRANSCRIPT)[0] == "exact"


def test_curly_quotes_whitespace_exact():
    t = "He said “we’re   confident” in demand."
    assert check_quote("we're confident", t)[0] == "exact"


def test_fuzzy_minor_typo():
    assert check_quote("Revenue grew 12% year over year to a record $10 bilion", TRANSCRIPT)[0] == "fuzzy"


def test_not_found():
    assert check_quote("We will double revenue next year and buy back half the company", TRANSCRIPT)[0] == "not_found"


def test_ellipsis_parts():
    assert check_quote("Revenue grew 12% ... raising full-year guidance", TRANSCRIPT)[0] == "exact"
    assert check_quote("Revenue grew 12% ... we are exiting China", TRANSCRIPT)[0] == "not_found"


def test_no_evidence():
    assert ground_item({"evidence": []}, TRANSCRIPT)[0] == "no_evidence"


# ------------------------------------------------------------------ pipeline
def test_run_analysis_happy_path(conn):
    res = run_analysis(ticker="TEST", period="2024Q4", transcript=TRANSCRIPT, model="claude-haiku-5-5",
                       conn=conn, llm=FakeLLM(), judge_model="claude-haiku-5-5")
    run = db.get_run(conn, res["run_id"])
    assert run["status"] == "done"
    steps = [c["step"] for c in db.get_calls(conn, res["run_id"])]
    assert sorted(steps) == sorted(["signals", "risks", "catalysts", "synthesis", "judge"])
    items = db.get_items(conn, res["run_id"])
    assert len(items) == 4
    made_up = next(i for i in items if i["content"].get("name") == "Made Up")
    assert made_up["grounding"] == "ungrounded" and made_up["support"] == "unsupported"
    assert res["metrics"]["grounding_rate"] == pytest.approx(0.75)


def test_full_transcript_not_truncated(conn):
    long_t = TRANSCRIPT + (" filler sentence about operations." * 2000) + " END-MARKER-XYZ"
    assert len(long_t) > 60_000
    fake = FakeLLM()
    run_analysis(ticker="TEST", period="2024Q4", transcript=long_t, model="claude-haiku-5-5",
                 conn=conn, llm=fake, judge_model=None)
    for c in fake.calls:
        assert "END-MARKER-XYZ" in c["system"][0]["text"]
    # cached prefix (tools + system) must be identical across agents for prompt caching to hit
    assert len({c["system"][0]["text"] for c in fake.calls}) == 1
    import json
    agent_calls = [c for c in fake.calls if "tools" in c]
    assert len(agent_calls) == 4
    assert len({json.dumps(c["tools"], sort_keys=True) for c in agent_calls}) == 1


def test_failed_run_marked_failed(conn):
    with pytest.raises(RunFailed) as ei:
        run_analysis(ticker="TEST", period="2024Q4", transcript=TRANSCRIPT, model="claude-haiku-5-5",
                     conn=conn, llm=FakeLLM(fail_step="risks"), judge_model=None)
    run = db.get_run(conn, ei.value.run_id)
    assert run["status"] == "failed" and "simulated" in run["error"]
    assert any(c["status"] == "error" for c in db.get_calls(conn, ei.value.run_id))


def test_empty_transcript_fails(conn):
    with pytest.raises(RunFailed):
        run_analysis(ticker="T", period="p", transcript="  ", model="claude-haiku-5-5", conn=conn,
                     llm=FakeLLM(), judge_model=None)
