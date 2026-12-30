from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from backend.app.graph.nodes import (
    analyze_tables,
    clarify_request,
    plan_task,
    retrieve_evidence,
    synthesize_answer,
    verify_evidence,
)
from backend.app.graph.quality import quality_gate
from backend.app.graph.state import AgentState


def build_graph(checkpointer: Any | None = None) -> Any:
    """Build the production LangGraph workflow.

    LangGraph is a required runtime dependency. Import failures are surfaced at
    startup so a deployment cannot silently run a different orchestration mode.
    """

    graph = StateGraph(AgentState)
    graph.add_node("planner", plan_task)
    graph.add_node("retrieval", retrieve_evidence)
    graph.add_node("table_analyst", analyze_tables)
    graph.add_node("verifier", verify_evidence)
    graph.add_node("quality_gate", quality_gate)
    graph.add_node("synthesizer", synthesize_answer)
    graph.add_node("clarifier", clarify_request)
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "retrieval")
    graph.add_edge("retrieval", "table_analyst")
    graph.add_edge("table_analyst", "verifier")
    graph.add_edge("verifier", "quality_gate")
    graph.add_conditional_edges(
        "quality_gate",
        lambda state: "clarifier" if state.get("needs_clarification") else "synthesizer",
        {"clarifier": "clarifier", "synthesizer": "synthesizer"},
    )
    graph.add_edge("clarifier", END)
    graph.add_edge("synthesizer", END)
    return graph.compile(checkpointer=checkpointer)
