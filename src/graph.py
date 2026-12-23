from typing import Any, Dict, TypedDict

from langgraph.graph import END, StateGraph

from .agents import catalyst_agent, ingestion_agent, risk_agent, signal_extraction_agent, synthesis_agent
from .verify import verify_packet


class GraphState(TypedDict, total=False):
    ctx: Any  # RunContext: llm client, model, judge model (not serialized)
    ticker: str
    quarter: str
    transcript_text: str
    transcript_chars: int

    summary: str
    signals: Any
    risks: Any
    catalysts: Any

    final_packet: Dict[str, Any]
    items: Any
    metrics: Dict[str, Any]


def verify_node(state: Dict[str, Any]) -> Dict[str, Any]:
    ctx = state["ctx"]
    items, metrics = verify_packet(state["final_packet"], state["transcript_text"],
                                   llm=ctx.llm if ctx.judge_model else None, model=ctx.judge_model)
    return {"items": items, "metrics": metrics}


def build_graph():
    g = StateGraph(GraphState)
    g.add_node("ingest", ingestion_agent)
    g.add_node("signals", signal_extraction_agent)
    g.add_node("risks", risk_agent)
    g.add_node("catalysts", catalyst_agent)
    g.add_node("synthesis", synthesis_agent)
    g.add_node("verify", verify_node)

    g.set_entry_point("ingest")
    g.add_edge("ingest", "signals")
    # signals warms the prompt cache; risks and catalysts then run in parallel and read it.
    g.add_edge("signals", "risks")
    g.add_edge("signals", "catalysts")
    g.add_edge(["risks", "catalysts"], "synthesis")
    g.add_edge("synthesis", "verify")
    g.add_edge("verify", END)
    return g.compile()
