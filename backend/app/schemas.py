from __future__ import annotations

from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field


class Citation(BaseModel):
    evidence_id: Optional[str] = None
    doc_id: str
    page: Optional[int] = None
    locator: Optional[str] = None
    table_id: Optional[str] = None
    quote: str = ""
    support_score: float = Field(default=0.0, ge=0.0, le=1.0)


class CandidateEvidence(BaseModel):
    evidence_id: str
    doc_id: str
    page: Optional[int] = Field(default=None, ge=1)
    parent_id: Optional[str] = None
    table_id: Optional[str] = None
    text: str
    token_count: int = Field(default=0, ge=0)
    fact_ids: list[str] = Field(default_factory=list)
    support_score: float = Field(default=0.0, ge=0.0, le=1.0)
    citation: Optional[Citation] = None
    kind: Literal["paragraph", "table", "formula", "metadata", "parent", "child"] = "paragraph"
    evidence_type: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    thread_id: Optional[str] = None
    query: str = Field(min_length=1)
    doc_ids: list[str] = Field(default_factory=list)
    domain: Optional[str] = None
    answer_format: Literal["freeform", "mcq", "multi", "tf"] = "freeform"
    options: dict[str, str] = Field(default_factory=dict)
    candidate_evidence: list[CandidateEvidence] = Field(default_factory=list)
    token_budget: int = Field(default=4000, ge=256, le=120000)
    top_k: int = Field(default=8, ge=1, le=50)
    use_retrieval: bool = True
    stream: bool = False


class ChatResponse(BaseModel):
    thread_id: str
    status: Literal["completed", "needs_clarification", "failed"]
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    evidence: list[CandidateEvidence] = Field(default_factory=list)
    trace: list[dict[str, Any]] = Field(default_factory=list)
    token_used: int = 0
    token_budget: int = 0
    quality: dict[str, float] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    agent_messages: list[dict[str, Any]] = Field(default_factory=list)
    compression_stats: dict[str, Union[float, int, bool]] = Field(default_factory=dict)
    route_action: str = ""
    retrieval_count: int = 0
    model_call_enabled: bool = False


class DocumentUploadResponse(BaseModel):
    doc_id: str
    filename: str
    status: Literal["accepted", "rejected", "failed"]
    page_count: int = 0
    chunk_count: int = 0
    content_hash: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)
    error: Optional[str] = None


class RewardRequest(BaseModel):
    correctness: float = Field(default=0.0, ge=0.0, le=1.0)
    citation_support: float = Field(default=0.0, ge=0.0, le=1.0)
    coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    total_tokens: int = Field(default=0, ge=0)
    token_budget: int = Field(default=4000, ge=1)
    latency_ms: int = Field(default=0, ge=0)
    invalid_tool_calls: int = Field(default=0, ge=0)
    unsupported_claim_rate: float = Field(default=0.0, ge=0.0, le=1.0)


class AgentInvokeRequest(BaseModel):
    query: str = Field(min_length=1)
    thread_id: Optional[str] = None
    context: str = ""
    candidate_evidence: list[CandidateEvidence] = Field(default_factory=list)
    token_budget: int = Field(default=2000, ge=128, le=120000)


class SessionReplayRequest(BaseModel):
    """Controls a session replay preview or an explicit execution."""

    execute: bool = False
    include_trace: bool = True
