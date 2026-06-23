from __future__ import annotations

"""Core data schemas for FinMemAgent.

All dataclasses used across the agent pipeline: questions, documents,
memory facts, retrieval plans, budget allocations, and reasoning results.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Document / Preprocessing
# ---------------------------------------------------------------------------

@dataclass
class DocMeta:
    """Document metadata from document_registry."""
    doc_id: str
    domain: str
    title: str = ""
    source_path: str = ""
    year: int | None = None
    company: str = ""
    product: str = ""
    page_count: int = 0


@dataclass
class ChunkRecord:
    """A single chunk from the chunk store."""
    chunk_id: str
    doc_id: str
    domain: str
    pages: list[int] = field(default_factory=list)
    heading_path: list[str] = field(default_factory=list)
    text: str = ""
    score: float = 0.0
    source_path: str = ""
    chunk_type: str = "paragraph"   # paragraph | table | clause | heading
    token_estimate: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "domain": self.domain,
            "pages": self.pages,
            "heading_path": self.heading_path,
            "text": self.text,
            "score": self.score,
            "chunk_type": self.chunk_type,
        }


@dataclass
class BlockRecord:
    """Parsed block from PDF preprocessing."""
    block_id: str
    doc_id: str
    page: int
    bbox: list[float] = field(default_factory=list)
    text: str = ""
    block_type: str = "paragraph"  # paragraph | table | heading | list
    heading_path: list[str] = field(default_factory=list)


@dataclass
class TableRecord:
    """Extracted table record."""
    table_id: str
    doc_id: str
    page: int
    caption: str = ""
    headers: list[str] = field(default_factory=list)
    markdown: str = ""
    source_path: str = ""


# ---------------------------------------------------------------------------
# Questions
# ---------------------------------------------------------------------------

@dataclass
class QuestionRecord:
    """Parsed question from question_registry."""
    qid: str
    domain: str
    split: str                  # A or B
    question: str
    options: dict[str, str]     # {"A": "...", "B": "...", ...}
    answer_format: str          # mcq | multi | tf
    qtype: str = ""             # 单选题 | 多选题 | 判断题
    doc_ids: list[str] = field(default_factory=list)
    source_path: str = ""


# ---------------------------------------------------------------------------
# Memory / Facts
# ---------------------------------------------------------------------------

@dataclass
class FactRecord:
    """Atomic fact extracted from evidence."""
    fact_id: str
    fact_type: str              # numeric | clause | obligation | entity
    subject: str = ""
    predicate: str = ""
    object_value: str = ""
    value_norm: float | None = None
    unit: str = ""
    source_chunk_id: str = ""
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "fact_id": self.fact_id,
            "fact_type": self.fact_type,
            "subject": self.subject,
            "predicate": self.predicate,
            "object_value": self.object_value,
            "value_norm": self.value_norm,
            "unit": self.unit,
            "source_chunk_id": self.source_chunk_id,
        }


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------

@dataclass
class QueryPlan:
    """Structured query plan from question parsing."""
    main_query: str = ""
    domain: str = ""
    doc_ids: list[str] = field(default_factory=list)
    clause_refs: list[str] = field(default_factory=list)    # e.g. ["47", "81"]
    metrics: list[str] = field(default_factory=list)         # e.g. ["资产负债率"]
    entities: list[str] = field(default_factory=list)        # company/product names
    years: list[int] = field(default_factory=list)
    numbers: list[dict[str, Any]] = field(default_factory=list)
    option_queries: dict[str, str] = field(default_factory=dict)
    keywords: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Token Budget
# ---------------------------------------------------------------------------

@dataclass
class TokenBudget:
    """Per-question token budget allocation."""
    evidence: int = 6000     # tokens for evidence retrieval/packing
    reasoning: int = 5000    # tokens for option judging
    verify: int = 1500       # tokens for verifier/self-check


# ---------------------------------------------------------------------------
# Reasoning Results
# ---------------------------------------------------------------------------

@dataclass
class OptionJudgment:
    """Judgment for a single option."""
    option: str
    verdict: str            # true | false | unknown
    confidence: float = 0.5
    evidence_ids: list[str] = field(default_factory=list)
    calculation: str = ""
    reason: str = ""


@dataclass
class CalcResult:
    """Deterministic calculation result."""
    calc_type: str = ""         # yoy | ratio | threshold
    has_calc: bool = False
    result: dict[str, Any] = field(default_factory=dict)
    matches_claim: bool | None = None


@dataclass
class VerdictResult:
    """Verifier output for a question."""
    keep_or_revise: str = "keep"  # keep | revise
    revised_answer: str = ""
    revised_judgments: list[dict[str, Any]] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    confidence: float = 0.5


@dataclass
class AnswerResult:
    """Final answer for a single question."""
    qid: str
    answer: str
    mode: str = "direct"        # direct | verified | self_checked
    judgments: list[dict[str, Any]] = field(default_factory=list)
    confidence: float = 0.5
    evidence_ids: list[str] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


# ---------------------------------------------------------------------------
# SubQuery (RAG decomposition)
# ---------------------------------------------------------------------------

@dataclass
class SubQuery:
    """A decomposed sub-query for iterative retrieval."""
    query_text: str
    target_option: str = ""
    priority: int = 0
    source: str = "rule"  # "rule" | "qwen" | "gap"


# ---------------------------------------------------------------------------
# Doc Card (B榜)
# ---------------------------------------------------------------------------

@dataclass
class DocCard:
    """Document card for B榜 candidate resolution."""
    doc_id: str
    domain: str
    title: str = ""
    year: int | None = None
    company: str = ""
    product: str = ""
    keywords: list[str] = field(default_factory=list)
    page_count: int = 0
