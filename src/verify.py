"""Guardrail step: quote grounding (deterministic) + claim-support judging (LLM)."""
from __future__ import annotations

import json

from .eval import citation_coverage
from .grounding import ground_item
from .schemas import JudgeOutput

KINDS = (("signals", "signal"), ("risks", "risk"), ("catalysts", "catalyst"))

JUDGE_SYSTEM = (
    "You are a strict fact-checker for equity research. For each numbered item you get a claim "
    "and the quotes offered as evidence. Judge ONLY whether the quotes, as written, support the "
    "claim. Do not use outside knowledge.\n"
    "- supported: the quotes clearly state what the claim says (including any numbers).\n"
    "- partial: the quotes support the gist but the claim adds detail, numbers or certainty they don't contain.\n"
    "- unsupported: the quotes don't back the claim, contradict it, or are missing.\n"
    "Return one verdict per item, using the item numbers given."
)


def claim_text(kind: str, c: dict) -> str:
    if kind == "signal":
        mag = f" ({c.get('magnitude')})" if c.get("magnitude") else ""
        return f"{c.get('name')}: direction {c.get('direction')}{mag}"
    if kind == "risk":
        return f"[{c.get('category')}, severity {c.get('severity')}] {c.get('description')}"
    return f"[{c.get('horizon')}] {c.get('description')}"


def flatten(packet: dict) -> list[dict]:
    items = []
    for key, kind in KINDS:
        for c in packet.get(key, []) or []:
            items.append({"kind": kind, "content": c})
    return items


def verify_packet(packet: dict, transcript: str, llm=None, model: str | None = None) -> tuple[list[dict], dict]:
    items = flatten(packet)
    cache: dict = {}
    for it in items:
        it["grounding"], it["quotes"] = ground_item(it["content"], transcript, _norm_cache=cache)
        it["content"]["_quote_checks"] = it["quotes"]

    if llm is not None and model and items:
        lines = []
        for n, it in enumerate(items, 1):
            quotes = [e.get("quote", "") for e in it["content"].get("evidence", [])]
            lines.append(f"Item {n}\nClaim: {claim_text(it['kind'], it['content'])}\nQuotes: {json.dumps(quotes)}")
        out, _ = llm.call(
            step="judge", model=model,
            system=[{"type": "text", "text": JUDGE_SYSTEM}],
            user="\n\n".join(lines), output_model=JudgeOutput,
        )
        by_num = {v.item_number: v for v in out.verdicts}
        for n, it in enumerate(items, 1):
            v = by_num.get(n)
            it["support"] = v.verdict if v else "missing"
            it["support_reason"] = v.reason if v else "judge returned no verdict"

    n = len(items) or 1
    metrics = {
        "items": len(items),
        "grounding_rate": sum(i["grounding"] == "grounded" for i in items) / n if items else 0.0,
        "ungrounded_items": sum(i["grounding"] in ("ungrounded", "partial", "no_evidence") for i in items),
        "citation_coverage": citation_coverage(packet),
    }
    if items and "support" in items[0]:
        metrics["support_rate"] = sum(i["support"] == "supported" for i in items) / n
        metrics["unsupported_items"] = sum(i["support"] == "unsupported" for i in items)
    return items, metrics
