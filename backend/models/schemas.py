"""Pydantic models for API request/response schemas."""

from pydantic import BaseModel, Field
from typing import Optional


class ChatRequest(BaseModel):
    session_id: str = Field(..., description="Session ID for conversation continuity")
    question: str = Field(..., description="Question text")
    domain: Optional[str] = Field(None, description="Domain: financial_reports, regulatory, etc.")
    doc_ids: Optional[list[str]] = Field(None, description="Document IDs to search")
    options: Optional[dict[str, str]] = Field(None, description="Options dict if pre-parsed")


class ChatResponse(BaseModel):
    qid: str
    answer: str
    confidence: float
    mode: str
    reasoning_chain: str
    judgments: list[dict]
    evidence_ids: list[str]
    total_tokens: int


class SessionInfo(BaseModel):
    session_id: str
    created_at: str
    questions_answered: int
    memory_stats: dict
    token_usage: dict


class SessionListResponse(BaseModel):
    sessions: list[SessionInfo]


class UploadResponse(BaseModel):
    doc_id: str
    domain: str
    chunks_count: int
    status: str


class EvalStartRequest(BaseModel):
    split: str = Field("A", description="Dataset split: A or B")
    limit: Optional[int] = Field(None, description="Max questions to evaluate")


class EvalStatusResponse(BaseModel):
    job_id: str
    status: str  # pending, running, completed, failed
    progress: Optional[dict] = None
    results: Optional[dict] = None
