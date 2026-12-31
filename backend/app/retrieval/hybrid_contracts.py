"""Serializable contracts shared by hybrid retrieval channels."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


FILTER_ALIASES = {
    "company": "company_name",
    "company_id": "company_id",
    "company_name": "company_name",
    "year": "fiscal_year",
    "fiscal_year": "fiscal_year",
    "product": "product_name",
    "product_id": "product_id",
    "product_name": "product_name",
    "version": "document_version",
    "document_version": "document_version",
    "domain": "domain",
    "unit": "unit",
    "currency": "currency",
    "table_id": "table_id",
}


def _value_list(value: Any) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set, frozenset)):
        return list(value)
    return [value]


def _canonical_value(value: Any) -> str:
    return " ".join(str(value).strip().casefold().split())


@dataclass
class RetrievalQuery:
    raw_query: str
    expanded_queries: List[str] = field(default_factory=list)
    doc_ids: List[str] = field(default_factory=list)
    filters: Dict[str, Any] = field(default_factory=dict)
    options: Dict[str, str] = field(default_factory=dict)
    top_k: int = 8
    per_channel_k: int = 24
    min_support_score: float = 0.0
    request_id: str = ""
    trace_id: str = ""
    table_only: bool = False

    def __post_init__(self) -> None:
        self.raw_query = str(self.raw_query or "").strip()
        if not self.expanded_queries:
            self.expanded_queries = [self.raw_query] if self.raw_query else []
        self.expanded_queries = list(dict.fromkeys(str(item).strip() for item in self.expanded_queries if str(item).strip()))
        self.doc_ids = [str(item) for item in self.doc_ids if str(item)]
        self.filters = normalize_filters(self.filters)
        self.options = {str(key): str(value) for key, value in self.options.items() if str(value).strip()}
        self.top_k = max(1, int(self.top_k))
        self.per_channel_k = max(1, int(self.per_channel_k))
        self.min_support_score = min(1.0, max(0.0, float(self.min_support_score)))

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "RetrievalQuery":
        return cls(**dict(value))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "raw_query": self.raw_query,
            "expanded_queries": list(self.expanded_queries),
            "doc_ids": list(self.doc_ids),
            "filters": dict(self.filters),
            "options": dict(self.options),
            "top_k": self.top_k,
            "per_channel_k": self.per_channel_k,
            "min_support_score": self.min_support_score,
            "request_id": self.request_id,
            "trace_id": self.trace_id,
            "table_only": self.table_only,
        }


@dataclass
class ChannelHit:
    evidence_id: str
    doc_id: str
    page: int = 0
    channel: str = "structured"
    raw_score: float = 0.0
    normalized_score: float = 0.0
    query_variant: str = ""
    parent_id: Optional[str] = None
    table_id: Optional[str] = None
    fact_ids: List[str] = field(default_factory=list)
    option_key: Optional[str] = None
    text: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    citation: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.page = int(self.page or 0)
        self.raw_score = float(self.raw_score or 0.0)
        self.normalized_score = min(1.0, max(0.0, float(self.normalized_score or 0.0)))
        if not self.citation:
            self.citation = {
                "evidence_id": self.evidence_id,
                "doc_id": self.doc_id,
                "page": self.page,
                "locator": self.evidence_id,
                "quote": self.text[:800],
            }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "doc_id": self.doc_id,
            "page": self.page,
            "channel": self.channel,
            "raw_score": self.raw_score,
            "normalized_score": self.normalized_score,
            "query_variant": self.query_variant,
            "parent_id": self.parent_id,
            "table_id": self.table_id,
            "fact_ids": list(self.fact_ids),
            "option_key": self.option_key,
            "text": self.text,
            "metadata": dict(self.metadata),
            "citation": dict(self.citation),
        }


@dataclass
class FusedEvidence:
    evidence_id: str
    doc_id: str
    page: int = 0
    fused_score: float = 0.0
    channel_scores: Dict[str, float] = field(default_factory=dict)
    parent_id: Optional[str] = None
    table_id: Optional[str] = None
    fact_ids: List[str] = field(default_factory=list)
    text: str = ""
    citation: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    dedupe_key: str = ""
    filter_match: bool = True
    trace: List[Dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.fused_score = float(self.fused_score or 0.0)
        if not self.dedupe_key:
            self.dedupe_key = self.evidence_id
        if not self.citation:
            self.citation = {
                "evidence_id": self.evidence_id,
                "doc_id": self.doc_id,
                "page": self.page,
                "locator": self.evidence_id,
                "quote": self.text[:800],
            }

    @classmethod
    def from_hit(cls, hit: ChannelHit, *, fused_score: Optional[float] = None) -> "FusedEvidence":
        score = hit.normalized_score if fused_score is None else fused_score
        return cls(
            evidence_id=hit.evidence_id,
            doc_id=hit.doc_id,
            page=hit.page,
            fused_score=score,
            channel_scores={hit.channel: hit.normalized_score},
            parent_id=hit.parent_id,
            table_id=hit.table_id,
            fact_ids=list(hit.fact_ids),
            text=hit.text,
            citation=dict(hit.citation),
            metadata=dict(hit.metadata),
            trace=[{"channel": hit.channel, "query_variant": hit.query_variant, "raw_score": hit.raw_score}],
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "doc_id": self.doc_id,
            "page": self.page,
            "fused_score": self.fused_score,
            "channel_scores": dict(self.channel_scores),
            "parent_id": self.parent_id,
            "table_id": self.table_id,
            "fact_ids": list(self.fact_ids),
            "text": self.text,
            "citation": dict(self.citation),
            "metadata": dict(self.metadata),
            "dedupe_key": self.dedupe_key,
            "filter_match": self.filter_match,
            "trace": [dict(item) for item in self.trace],
        }


def normalize_filters(filters: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    normalized: Dict[str, Any] = {}
    for key, value in (filters or {}).items():
        canonical = FILTER_ALIASES.get(str(key), str(key))
        if value is None or value == "":
            continue
        values = _value_list(value)
        normalized[canonical] = values if len(values) != 1 else values[0]
    return normalized


def normalize_metadata(metadata: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    source: Dict[str, Any] = dict(metadata or {})
    nested = source.get("extra_index_fields")
    if isinstance(nested, Mapping):
        source.update({key: value for key, value in nested.items() if key not in source})
    result: Dict[str, Any] = {}
    for key in FILTER_ALIASES.values():
        if key in source and source[key] not in (None, ""):
            result[key] = source[key]
    for alias, canonical in FILTER_ALIASES.items():
        if canonical not in result and alias in source and source[alias] not in (None, ""):
            result[canonical] = source[alias]
    return result


def values_match(actual: Any, expected: Any) -> bool:
    actual_values = _value_list(actual)
    expected_values = _value_list(expected)
    if not expected_values:
        return True
    actual_norm = {_canonical_value(value) for value in actual_values}
    return any(_canonical_value(value) in actual_norm for value in expected_values)


def matches_filters(metadata: Optional[Mapping[str, Any]], filters: Optional[Mapping[str, Any]]) -> bool:
    fields = normalize_metadata(metadata)
    for key, expected in normalize_filters(filters).items():
        if key not in fields or not values_match(fields[key], expected):
            return False
    return True


__all__ = [
    "ChannelHit",
    "FusedEvidence",
    "RetrievalQuery",
    "FILTER_ALIASES",
    "matches_filters",
    "normalize_filters",
    "normalize_metadata",
    "values_match",
]
