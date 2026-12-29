from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict, Union


class AgentState(TypedDict, total=False):
    thread_id: str
    user_id: str
    query: str
    doc_ids: List[str]
    domain: str
    answer_format: str
    options: Dict[str, str]
    task_type: str
    plan: List[Dict[str, Any]]
    required_facts: List[str]
    candidate_evidence: List[Dict[str, Any]]
    selected_evidence: List[Dict[str, Any]]
    table_facts: List[Dict[str, Any]]
    memory: Dict[str, Any]
    token_budget: int
    token_used: int
    tool_trace: List[Dict[str, Any]]
    agent_messages: List[Dict[str, Any]]
    compressed_context: str
    compression_stats: Dict[str, Union[float, int, bool]]
    route_action: str
    citations: List[Dict[str, Any]]
    answer: str
    quality: Dict[str, float]
    needs_clarification: bool
    status: str
    error: Optional[str]
