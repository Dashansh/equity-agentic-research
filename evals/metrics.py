"""Eval scoring: LLM fact matcher + plain metric math."""
from __future__ import annotations

import json
import math

from pydantic import BaseModel

from src.verify import claim_text


class GoldMatch(BaseModel):
    gold_id: str
    matched_items: list[int]


class TrapCheck(BaseModel):
    trap_id: str
    asserted_by_items: list[int]


class MatchOutput(BaseModel):
    gold: list[GoldMatch]
    traps: list[TrapCheck]


MATCH_SYSTEM = (
    "You grade an equity research extraction against an answer key.\n"
    "GOLD facts: for each, list the numbers of extracted items that state the same fact. Wording can "
    "differ, but key numbers and the direction of change must agree. An item that mentions the topic "
    "but has the wrong number or direction does NOT match. Item type (signal/risk/catalyst) does not matter.\n"
    "TRAPS: things the transcript mentions only to deny or rule out. List the numbers of items that "
    "present the trap as actually happening or planned. An item that correctly reports the denial "
    "(e.g. 'no buyback planned') is NOT a trap hit.\n"
    "Return every gold id and every trap id exactly once; use an empty list when nothing matches."
)


def match_facts(llm, model: str, items: list[dict], gold: list[dict], traps: list[dict]) -> MatchOutput:
    lines = [f"[{n}] ({it['kind']}) {claim_text(it['kind'], it['content'])}" for n, it in enumerate(items, 1)]
    key = {
        "gold": [{"gold_id": f"G{i}", "fact": g["fact"]} for i, g in enumerate(gold, 1)],
        "traps": [{"trap_id": f"T{i}", "fact": t["fact"]} for i, t in enumerate(traps, 1)],
    }
    user = "ANSWER KEY:\n" + json.dumps(key, indent=1) + "\n\nEXTRACTED ITEMS:\n" + "\n".join(lines)
    out, _ = llm.call("fact_match", model, [{"type": "text", "text": MATCH_SYSTEM}], user, MatchOutput)
    return out


def fact_recall(match: MatchOutput, n_gold: int) -> float:
    if n_gold == 0:
        return 1.0
    hit = {g.gold_id for g in match.gold if g.matched_items}
    return len(hit) / n_gold


def trap_hits(match: MatchOutput) -> int:
    return sum(1 for t in match.traps if t.asserted_by_items)


def percentile(xs: list[float], p: float) -> float:
    """Nearest-rank percentile, p in [0, 100]."""
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return float("nan")
    k = max(1, math.ceil(p / 100 * len(xs)))
    return xs[k - 1]


def mean(xs) -> float:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else float("nan")
