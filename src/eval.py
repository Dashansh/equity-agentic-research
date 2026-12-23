from typing import Dict, Any, List


def citation_coverage(packet: Dict[str, Any]) -> float:
    """
    % of items (signals/risks/catalysts) that include at least one evidence quote.
    """
    items: List[Dict[str, Any]] = []
    items += packet.get("signals", [])
    items += packet.get("risks", [])
    items += packet.get("catalysts", [])

    if not items:
        return 0.0

    with_evidence = 0
    for it in items:
        ev = it.get("evidence", [])
        if isinstance(ev, list) and len(ev) >= 1 and isinstance(ev[0], dict) and ev[0].get("quote"):
            with_evidence += 1
    return with_evidence / len(items)
