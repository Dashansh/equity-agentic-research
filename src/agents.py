"""Agent nodes. Each reads the full transcript from a shared, cached system block.

Caching design: the system prompt (analyst preamble + full transcript) is byte-identical
for every agent and marked with cache_control. The first agent (signals) writes the cache;
risks and catalysts run in parallel afterwards and read it; synthesis reads it too.
Task-specific instructions go in the user message, after the cached prefix.
"""
from __future__ import annotations

import json
from typing import Any, Dict

from .config import CHARS_PER_TOKEN, MAX_INPUT_TOKENS
from .schemas import CatalystsOut, ResearchPacket, RisksOut, SignalsOut, SynthesisOut

PREAMBLE = (
    "You are a meticulous sell-side equity research analyst reading an earnings call transcript.\n"
    "Rules:\n"
    "1. Only claim what the transcript supports. No outside knowledge about the company.\n"
    "2. Every evidence quote must be copied word-for-word from the transcript (a short span, "
    "ideally under 40 words). Do not paraphrase inside quotes, do not stitch sentences together.\n"
    "3. If a figure is not stated in the transcript, leave magnitude empty rather than guessing.\n"
    "4. Confidence reflects how clearly the transcript supports the item (0.0-1.0).\n"
)

# v2 came out of failure analysis on real transcripts: the judge marked most items "partial"
# because claims packed in figures (e.g. "$26.6B, up 12%") that their 1-2 quotes didn't contain.
CITATION_RULE = (
    "5. Citation completeness: every number, name and specific detail in an item (including its "
    "magnitude and description) must appear in at least one of that item's quotes. Use up to 3 quotes "
    "per item. If you cannot quote a detail, leave it out of the item.\n"
)

PROMPT_VERSIONS = {"v1": PREAMBLE, "v2": PREAMBLE + CITATION_RULE}
DEFAULT_PROMPT_VERSION = "v2"


class TranscriptTooLarge(ValueError):
    pass


def _strict_schema(s):
    """Strict tool use needs additionalProperties: false and every property required on each object."""
    if isinstance(s, dict):
        if s.get("type") == "object" and "properties" in s:
            s["additionalProperties"] = False
            s["required"] = list(s["properties"])
        for v in s.values():
            _strict_schema(v)
    elif isinstance(s, list):
        for v in s:
            _strict_schema(v)
    return s


def _tool(name: str, model, desc: str) -> dict:
    # strict: the API guarantees the tool input matches the schema. Added after an eval run where
    # Haiku returned `evidence` as an object instead of a list and the run failed validation.
    return {"name": name, "description": desc, "strict": True,
            "input_schema": _strict_schema(model.model_json_schema())}


# Identical, deterministic tool list on every agent call -> identical cached prefix.
TOOLS = [
    _tool("submit_signals", SignalsOut, "Submit the call summary and extracted signals."),
    _tool("submit_risks", RisksOut, "Submit the extracted risks."),
    _tool("submit_catalysts", CatalystsOut, "Submit the extracted catalysts."),
    _tool("submit_synthesis", SynthesisOut, "Submit the final summary, trade hypothesis and confidence."),
]


def _system(state: Dict[str, Any]) -> list[dict]:
    header = f"Ticker: {state['ticker']}\nPeriod: {state['quarter']}\n\n=== TRANSCRIPT START ===\n"
    return [{
        "type": "text",
        "text": PROMPT_VERSIONS[state["ctx"].prompt_version] + "\n" + header + state["transcript_text"]
                + "\n=== TRANSCRIPT END ===",
        "cache_control": {"type": "ephemeral"},
    }]


def _CALL(tool: str) -> str:
    return f"\n\nSubmit your answer by calling the {tool} tool exactly once. Do not call any other tool."


def _ctx(state):
    return state["ctx"]


def ingestion_agent(state: Dict[str, Any]) -> Dict[str, Any]:
    """Validates the transcript. No truncation: the whole call is processed."""
    text = state["transcript_text"]
    if not text or not text.strip():
        raise ValueError("Transcript is empty.")
    est_tokens = len(text) / CHARS_PER_TOKEN
    if est_tokens > MAX_INPUT_TOKENS:
        raise TranscriptTooLarge(
            f"Transcript is ~{est_tokens:,.0f} tokens, above the {MAX_INPUT_TOKENS:,} limit. "
            "Refusing to truncate silently; split it or use chunking."
        )
    return {"transcript_chars": len(text)}


def signal_extraction_agent(state: Dict[str, Any]) -> Dict[str, Any]:
    ctx = _ctx(state)
    user = (
        "TASK: Write a 3-5 sentence summary of the call, then identify 5-10 decision-relevant signals "
        "(guidance, demand, margins, pricing, growth, capex, capital return, product, competition). "
        "For each: name, direction (positive/negative/neutral for the stock), magnitude if stated, "
        "confidence, and 1-2 evidence quotes. Cover the Q&A section too, not just prepared remarks."
    )
    out, _ = ctx.llm.call_tool("signals", ctx.model, _system(state), user + _CALL("submit_signals"), TOOLS, "submit_signals", SignalsOut)
    return {"summary": out.summary, "signals": [s.model_dump() for s in out.signals]}


def risk_agent(state: Dict[str, Any]) -> Dict[str, Any]:
    ctx = _ctx(state)
    user = (
        "TASK: Identify 3-8 material risks raised or implied in the call (macro, regulatory, "
        "competition, execution, FX, supply chain, demand, margins). For each: category, description, "
        "severity (low/medium/high), confidence, and 1-2 evidence quotes. Analyst questions that "
        "management deflects are often risk signals."
    )
    out, _ = ctx.llm.call_tool("risks", ctx.model, _system(state), user + _CALL("submit_risks"), TOOLS, "submit_risks", RisksOut)
    return {"risks": [r.model_dump() for r in out.risks]}


def catalyst_agent(state: Dict[str, Any]) -> Dict[str, Any]:
    ctx = _ctx(state)
    user = (
        "TASK: Identify 2-6 potential catalysts (upcoming launches, events, guidance milestones, "
        "capital return, regulatory decisions). For each: description, horizon "
        "(near-term / 1-2 quarters / 1y+), confidence, and 1-2 evidence quotes."
    )
    out, _ = ctx.llm.call_tool("catalysts", ctx.model, _system(state), user + _CALL("submit_catalysts"), TOOLS, "submit_catalysts", CatalystsOut)
    return {"catalysts": [c.model_dump() for c in out.catalysts]}


def synthesis_agent(state: Dict[str, Any]) -> Dict[str, Any]:
    ctx = _ctx(state)
    extracted = {"draft_summary": state.get("summary", ""), "signals": state.get("signals", []),
                 "risks": state.get("risks", []), "catalysts": state.get("catalysts", [])}
    user = (
        "TASK: Using the transcript and the extracted items below, write the final summary "
        "(3-5 sentences), a balanced trade hypothesis (what would have to be true for the stock to "
        "re-rate up or down; no promises of returns), and an overall confidence (0-1) reflecting "
        "evidence quality and how mixed the signals are.\n\nEXTRACTED ITEMS:\n" + json.dumps(extracted)
    )
    out, _ = ctx.llm.call_tool("synthesis", ctx.model, _system(state), user + _CALL("submit_synthesis"), TOOLS, "submit_synthesis", SynthesisOut)
    packet = ResearchPacket(
        ticker=state["ticker"], quarter=state["quarter"], summary=out.summary,
        signals=state.get("signals", []), risks=state.get("risks", []),
        catalysts=state.get("catalysts", []), trade_hypothesis=out.trade_hypothesis,
        overall_confidence=min(max(out.overall_confidence, 0.0), 1.0),
    )
    return {"final_packet": packet.model_dump()}
