import os
import sys
import tempfile
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
_TMP = Path(tempfile.mkdtemp(prefix="equity-tests-"))
os.environ["EQUITY_LOG_PATH"] = str(_TMP / "test.log")  # keep test runs out of logs/app.log
os.environ["EQUITY_DB_PATH"] = str(_TMP / "default.db")

from src import db  # noqa: E402
from src.llm import CallRecord, LLMError  # noqa: E402
from src.schemas import (  # noqa: E402
    CatalystsOut, JudgeOutput, RisksOut, SignalsOut, SynthesisOut,
)

TRANSCRIPT = (
    "Operator: Welcome to the call. CEO: Revenue grew 12% year over year to a record $10 billion. "
    "We are raising full-year guidance to $4.20 per share. Gross margin was pressured by a 200 basis point "
    "foreign exchange headwind. CFO: We expect to launch our new platform in the third quarter. "
    "Analyst: What about competition in China? CEO: Competition remains intense and we are watching it closely."
)


class FakeLLM:
    """Stands in for LLMClient: canned outputs keyed by output model; records calls via sink."""

    def __init__(self, fail_step: str | None = None):
        self.sink = None
        self.fail_step = fail_step
        self.calls = []
        # Same as LLMClient: parallel nodes share one SQLite connection, so sink writes must not overlap.
        self._lock = threading.Lock()

    def _emit(self, rec):
        if self.sink:
            with self._lock:
                self.sink(rec)

    def call(self, step, model, system, user, output_model, effort="low", max_tokens=16000, _tools=None):
        entry = {"step": step, "system": system, "user": user}
        if _tools is not None:
            entry["tools"] = _tools
        self.calls.append(entry)  # list.append is atomic; parallel nodes call this concurrently
        rec = CallRecord(step=step, model=model, input_tokens=100, output_tokens=50, cost_usd=0.001, latency_ms=5)
        if step == self.fail_step:
            rec.status, rec.error = "error", "RateLimitError: simulated"
            self._emit(rec)
            raise LLMError(rec)
        ev = lambda q: [{"quote": q, "reason": "states it"}]  # noqa: E731
        canned = {
            SignalsOut: lambda: SignalsOut(summary="Strong quarter.", signals=[
                {"name": "Guidance Raised", "direction": "positive", "magnitude": "$4.20",
                 "confidence": 0.9, "evidence": ev("We are raising full-year guidance to $4.20 per share.")},
                {"name": "Made Up", "direction": "positive", "magnitude": "", "confidence": 0.5,
                 "evidence": ev("We will double revenue next year.")},
            ]),
            RisksOut: lambda: RisksOut(risks=[
                {"category": "FX", "description": "FX headwind on margin", "severity": "medium",
                 "confidence": 0.8, "evidence": ev("a 200 basis point foreign exchange headwind")}]),
            CatalystsOut: lambda: CatalystsOut(catalysts=[
                {"description": "New platform launch", "horizon": "1-2 quarters", "confidence": 0.7,
                 "evidence": ev("We expect to launch our new platform in the third quarter.")}]),
            SynthesisOut: lambda: SynthesisOut(summary="Final summary.", trade_hypothesis="Upside if launch lands.",
                                               overall_confidence=0.7),
            JudgeOutput: lambda: JudgeOutput(verdicts=[
                {"item_number": i, "verdict": "supported" if i != 2 else "unsupported", "reason": "r"}
                for i in range(1, 5)]),
        }
        out = canned[output_model]()
        self._emit(rec)
        return out, rec

    def call_tool(self, step, model, system, user, tools, tool_name, output_model, effort="low", max_tokens=16000):
        return self.call(step, model, system, user, output_model, effort, max_tokens, _tools=tools)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "test.db")
    yield c
    c.close()
