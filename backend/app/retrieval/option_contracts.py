"""Serializable contracts for independent option-level retrieval."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


def _unique_strings(values: Iterable[Any]) -> List[str]:
    result: List[str] = []
    seen = set()
    for value in values:
        text = " ".join(str(value or "").split())
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


@dataclass
class OptionQuery:
    """One isolated retrieval request for one answer option."""

    question_id: str
    option_key: str
    option_text: str
    query_variants: List[str] = field(default_factory=list)
    doc_ids: List[str] = field(default_factory=list)
    scope_query: Any = None
    top_k: int = 8
    request_id: str = ""
    trace: List[Dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.question_id = str(self.question_id or "")
        self.option_key = str(self.option_key or "")
        self.option_text = " ".join(str(self.option_text or "").split())
        self.query_variants = _unique_strings(self.query_variants)
        self.doc_ids = _unique_strings(self.doc_ids)
        self.top_k = max(1, int(self.top_k or 1))
        self.request_id = str(self.request_id or "")
        self.trace = [dict(item) for item in self.trace]

    @property
    def variants(self) -> List[str]:
        return list(self.query_variants)

    @property
    def primary_query(self) -> str:
        return self.query_variants[0] if self.query_variants else self.option_text

    def __iter__(self):
        return iter(self.query_variants)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        scope = payload.get("scope_query")
        if hasattr(scope, "to_dict"):
            payload["scope_query"] = scope.to_dict()
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "OptionQuery":
        return cls(**dict(payload))


@dataclass
class OptionEvidence:
    """Evidence returned for an option, retaining citation and channel trace."""

    option_key: str
    evidence_id: str
    doc_id: str = ""
    page: Optional[int] = None
    table_id: Optional[str] = None
    support_score: float = 0.0
    channel_scores: Dict[str, float] = field(default_factory=dict)
    citation: Dict[str, Any] = field(default_factory=dict)
    fact_ids: List[str] = field(default_factory=list)
    scope_key: str = ""
    trace: Dict[str, Any] = field(default_factory=dict)
    text: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.option_key = str(self.option_key or "")
        self.evidence_id = str(self.evidence_id or "")
        self.doc_id = str(self.doc_id or "")
        self.page = int(self.page) if self.page is not None else None
        self.table_id = str(self.table_id) if self.table_id is not None else None
        self.support_score = max(0.0, min(1.0, float(self.support_score or 0.0)))
        self.channel_scores = {str(key): float(value) for key, value in self.channel_scores.items()}
        self.fact_ids = _unique_strings(self.fact_ids)
        self.scope_key = str(self.scope_key or "")
        self.trace = dict(self.trace or {})
        self.text = str(self.text or "")
        self.metadata = dict(self.metadata or {})
        self.citation = dict(self.citation or {})
        self.citation.setdefault("evidence_id", self.evidence_id)
        self.citation.setdefault("locator", self.evidence_id)
        self.citation.setdefault("doc_id", self.doc_id)
        self.citation.setdefault("page", self.page)
        self.citation.setdefault("quote", self.text[:800])

    @property
    def citation_locator_valid(self) -> bool:
        return bool(self.evidence_id and self.citation.get("locator") == self.evidence_id and self.citation.get("page") is not None)

    @classmethod
    def from_candidate(cls, option_key: str, candidate: Any, *, trace: Optional[Mapping[str, Any]] = None) -> "OptionEvidence":
        if isinstance(candidate, Mapping):
            value = dict(candidate)
            metadata = dict(value.get("metadata") or {})
            citation = dict(value.get("citation") or {})
            get = value.get
        else:
            get = lambda name, default=None: getattr(candidate, name, default)
            metadata = dict(get("metadata", {}) or {})
            citation = dict(get("citation", {}) or {})
        scope = metadata.get("scope") if isinstance(metadata.get("scope"), Mapping) else {}
        scope_key = str(value.get("scope_key", "") if isinstance(candidate, Mapping) else get("scope_key", "")) or str(metadata.get("scope_key", "") or scope.get("scope_key", ""))
        evidence_id = str(get("evidence_id", get("id", citation.get("evidence_id", ""))) or citation.get("locator", ""))
        return cls(
            option_key=option_key,
            evidence_id=evidence_id,
            doc_id=str(get("doc_id", citation.get("doc_id", "")) or ""),
            page=get("page", citation.get("page")),
            table_id=get("table_id", metadata.get("table_id")),
            support_score=float(get("support_score", get("fused_score", get("score", 0.0))) or 0.0),
            channel_scores=dict(get("channel_scores", {}) or {}),
            citation=citation,
            fact_ids=list(get("fact_ids", metadata.get("fact_ids", [])) or []),
            scope_key=scope_key,
            trace=dict(trace or get("trace", {}) or {}),
            text=str(get("text", get("quote", citation.get("quote", ""))) or ""),
            metadata=metadata,
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "OptionEvidence":
        return cls(**dict(payload))


@dataclass
class OptionRetrievalReport:
    """Coverage and audit metrics for one option retrieval run."""

    question_id: str
    option_keys: List[str] = field(default_factory=list)
    covered_options: List[str] = field(default_factory=list)
    missing_options: List[str] = field(default_factory=list)
    cross_document_coverage: Dict[str, int] = field(default_factory=dict)
    option_evidence_overlap: Dict[str, int] = field(default_factory=dict)
    distractor_contamination_rate: Optional[float] = None
    citation_locator_valid_rate: Optional[float] = None
    fallbacks: List[str] = field(default_factory=list)
    latency_samples: List[float] = field(default_factory=list)
    token_estimates: Dict[str, int] = field(default_factory=dict)
    trace: Dict[str, Any] = field(default_factory=dict)
    evidence_count: int = 0

    def __post_init__(self) -> None:
        self.question_id = str(self.question_id or "")
        self.option_keys = _unique_strings(self.option_keys)
        self.covered_options = sorted(set(_unique_strings(self.covered_options)))
        self.missing_options = sorted(set(_unique_strings(self.missing_options)))
        self.cross_document_coverage = {str(key): int(value) for key, value in self.cross_document_coverage.items()}
        self.option_evidence_overlap = {str(key): int(value) for key, value in self.option_evidence_overlap.items()}
        if self.distractor_contamination_rate is not None:
            self.distractor_contamination_rate = max(0.0, min(1.0, float(self.distractor_contamination_rate)))
        if self.citation_locator_valid_rate is not None:
            self.citation_locator_valid_rate = max(0.0, min(1.0, float(self.citation_locator_valid_rate)))
        self.fallbacks = _unique_strings(self.fallbacks)
        self.latency_samples = [float(value) for value in self.latency_samples]
        self.token_estimates = {str(key): int(value) for key, value in self.token_estimates.items()}
        self.trace = dict(self.trace or {})
        self.evidence_count = int(self.evidence_count or 0)

    @property
    def option_coverage_at_k(self) -> float:
        return len(self.covered_options) / max(1, len(self.option_keys))

    @property
    def missing_option_rate(self) -> float:
        return len(self.missing_options) / max(1, len(self.option_keys))

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["option_coverage_at_k"] = self.option_coverage_at_k
        payload["missing_option_rate"] = self.missing_option_rate
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "OptionRetrievalReport":
        value = dict(payload)
        value.pop("option_coverage_at_k", None)
        value.pop("missing_option_rate", None)
        return cls(**value)


__all__ = ["OptionQuery", "OptionEvidence", "OptionRetrievalReport"]
