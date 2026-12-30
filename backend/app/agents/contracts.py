from __future__ import annotations

from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


AGENT_ROLES = (
    "planner",
    "document_agent",
    "retrieval_agent",
    "table_analyst",
    "verifier",
    "memory_agent",
    "synthesizer",
)


class AgentMessage(BaseModel):
    """Versioned structured handoff between logical Agents."""

    schema_version: Literal["1.0"] = "1.0"
    message_id: str = Field(default_factory=lambda: str(uuid4()))
    trace_id: str = Field(default_factory=lambda: str(uuid4()))
    thread_id: str
    sender: str
    recipient: str
    kind: Literal["handoff", "result", "error", "ack"] = "handoff"
    payload: dict[str, Any] = Field(default_factory=dict)
    token_budget: int = Field(default=0, ge=0)
    requires_ack: bool = True

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


ROLE_CONTRACTS: dict[str, dict[str, Any]] = {
    "planner": {
        "accepts": ["user_query", "thread_memory"],
        "emits": ["task_plan", "required_facts", "stop_conditions"],
        "tools": ["none", "clarify"],
        "token_budget": 768,
        "failure_boundary": "cannot assert a financial fact or answer an option",
    },
    "document_agent": {
        "accepts": ["document_manifest", "parse_result"],
        "emits": ["document_structure", "parse_quality", "table_map"],
        "tools": ["document_parse", "read_metadata"],
        "token_budget": 1024,
        "failure_boundary": "cannot generate semantic conclusions or modify source bytes",
    },
    "retrieval_agent": {
        "accepts": ["task_plan", "document_structure", "options"],
        "emits": ["candidate_evidence", "retrieval_actions", "coverage"],
        "tools": ["search_corpus", "expand_query"],
        "token_budget": 1536,
        "failure_boundary": "cannot publish unsupported evidence or rerank outside configured index",
    },
    "table_analyst": {
        "accepts": ["candidate_evidence"],
        "emits": ["table_facts", "calculations", "unit_checks"],
        "tools": ["read_table", "calculate"],
        "token_budget": 1536,
        "failure_boundary": "must stop on missing header, unit, period, or cell binding",
    },
    "verifier": {
        "accepts": ["candidate_evidence", "table_facts", "claims"],
        "emits": ["citations", "quality", "contradictions"],
        "tools": ["verify_citation"],
        "token_budget": 1536,
        "failure_boundary": "blocks claims whose subject, period, value, or condition is not supported",
    },
    "memory_agent": {
        "accepts": ["turn_trace", "verified_evidence"],
        "emits": ["compressed_memory", "evidence_pointers"],
        "tools": ["compress_context"],
        "token_budget": 768,
        "failure_boundary": "memory is navigation-only and cannot replace cited source evidence",
    },
    "synthesizer": {
        "accepts": ["verified_evidence", "compressed_memory", "answer_format"],
        "emits": ["answer", "citations", "warnings"],
        "tools": ["none"],
        "token_budget": 1536,
        "failure_boundary": "must return clarification when the quality gate fails",
    },
}
