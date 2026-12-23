"""Quote grounding: is each evidence quote actually in the transcript?"""
from __future__ import annotations

import re

from rapidfuzz import fuzz

_QUOTE_MAP = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                            "–": "-", "—": "-", " ": " "})
_ELLIPSIS = re.compile(r"\.\.\.|…|\[\.\.\.\]")
_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    t = text.translate(_QUOTE_MAP).lower()
    t = _WS.sub(" ", t)
    return t.strip(" \"'.,;:-")


def _check_part(part: str, transcript_norm: str, threshold: float) -> tuple[str, float]:
    p = normalize(part)
    if not p:
        return "exact", 1.0
    if p in transcript_norm:
        return "exact", 1.0
    score = fuzz.partial_ratio(p, transcript_norm) / 100
    return ("fuzzy" if score >= threshold else "not_found"), score


def check_quote(quote: str, transcript: str, threshold: float = 0.90,
                _norm_cache: dict | None = None) -> tuple[str, float]:
    """Return (status, score). Status is exact | fuzzy | not_found.

    Quotes containing an ellipsis are split and every part must be found.
    """
    if _norm_cache is not None:
        tn = _norm_cache.setdefault(id(transcript), normalize(transcript))
    else:
        tn = normalize(transcript)
    parts = [p for p in _ELLIPSIS.split(quote) if p.strip()]
    if not parts:
        return "not_found", 0.0
    results = [_check_part(p, tn, threshold) for p in parts]
    worst = min(s for _, s in results)
    if any(st == "not_found" for st, _ in results):
        return "not_found", worst
    if all(st == "exact" for st, _ in results):
        return "exact", 1.0
    return "fuzzy", worst


def ground_item(item: dict, transcript: str, threshold: float = 0.90,
                _norm_cache: dict | None = None) -> tuple[str, list[dict]]:
    """Return (grounding, per-quote details). grounding: grounded|partial|ungrounded|no_evidence."""
    evidence = item.get("evidence") or []
    quotes = [e.get("quote", "") for e in evidence if e.get("quote", "").strip()]
    if not quotes:
        return "no_evidence", []
    details = []
    for q in quotes:
        status, score = check_quote(q, transcript, threshold, _norm_cache)
        details.append({"quote": q, "status": status, "score": round(score, 3)})
    found = sum(d["status"] != "not_found" for d in details)
    if found == len(details):
        return "grounded", details
    if found == 0:
        return "ungrounded", details
    return "partial", details
