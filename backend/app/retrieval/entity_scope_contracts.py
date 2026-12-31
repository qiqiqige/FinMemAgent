"""Serializable contracts for entity and document scope isolation.

These dataclasses keep scope decisions explicit across parsing, retrieval and
verification. They do not infer missing metadata.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Mapping, Optional


@dataclass
class EntityRef:
    entity_type: str
    canonical_id: str
    display_name: str
    aliases: List[str] = field(default_factory=list)
    source: str = "unknown"
    confidence: float = 0.0

    def __post_init__(self) -> None:
        self.entity_type = str(self.entity_type or "unknown").strip().lower()
        self.canonical_id = str(self.canonical_id or "").strip()
        self.display_name = str(self.display_name or "").strip()
        self.aliases = list(dict.fromkeys(str(item).strip() for item in self.aliases if str(item).strip()))
        self.confidence = max(0.0, min(1.0, float(self.confidence or 0.0)))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DocumentScope:
    company_id: Optional[str] = None
    company_name: Optional[str] = None
    fiscal_year: Optional[str] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    product_id: Optional[str] = None
    product_name: Optional[str] = None
    document_id: Optional[str] = None
    document_version: Optional[str] = None
    domain: Optional[str] = None
    language: Optional[str] = None
    content_hash: Optional[str] = None
    scope_key: str = ""
    scope_confidence: float = 0.0
    ambiguities: List[str] = field(default_factory=list)
    sources: Dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "company_id", "company_name", "fiscal_year", "period_start", "period_end",
            "product_id", "product_name", "document_id", "document_version", "domain",
            "language", "content_hash",
        ):
            value = getattr(self, field_name)
            if value is not None:
                setattr(self, field_name, str(value).strip() or None)
        self.ambiguities = list(dict.fromkeys(str(item) for item in self.ambiguities if str(item)))
        self.sources = {str(key): str(value) for key, value in self.sources.items() if str(value)}
        self.scope_confidence = max(0.0, min(1.0, float(self.scope_confidence or 0.0)))

    def fields(self) -> Dict[str, Optional[str]]:
        return {
            "company_id": self.company_id,
            "company_name": self.company_name,
            "fiscal_year": self.fiscal_year,
            "period_start": self.period_start,
            "period_end": self.period_end,
            "product_id": self.product_id,
            "product_name": self.product_name,
            "document_id": self.document_id,
            "document_version": self.document_version,
            "domain": self.domain,
            "language": self.language,
            "content_hash": self.content_hash,
        }

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ScopeQuery:
    raw_query: str
    required: Dict[str, Any] = field(default_factory=dict)
    preferred: Dict[str, Any] = field(default_factory=dict)
    excluded: Dict[str, Any] = field(default_factory=dict)
    allow_unknown: bool = False
    clarification_required: bool = False
    scope_key: str = ""
    ambiguities: List[str] = field(default_factory=list)
    trace: List[Dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.raw_query = str(self.raw_query or "").strip()
        self.required = {str(key): value for key, value in self.required.items() if value not in (None, "", [])}
        self.preferred = {str(key): value for key, value in self.preferred.items() if value not in (None, "", [])}
        self.excluded = {str(key): value for key, value in self.excluded.items() if value not in (None, "", [])}
        self.ambiguities = list(dict.fromkeys(str(item) for item in self.ambiguities if str(item)))
        self.clarification_required = bool(self.clarification_required or self.ambiguities)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ScopeDecision:
    allowed: bool
    reason: str
    matched_fields: Dict[str, Any] = field(default_factory=dict)
    mismatched_fields: Dict[str, Any] = field(default_factory=dict)
    ambiguous_fields: List[str] = field(default_factory=list)
    source_scope_key: str = ""
    query_scope_key: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


SCOPE_FIELDS = (
    "company_id", "company_name", "fiscal_year", "period_start", "period_end",
    "product_id", "product_name", "document_id", "document_version", "domain",
    "language", "content_hash",
)


def scope_key_for(values: Mapping[str, Any]) -> str:
    """Return a stable, readable hash for normalized scope fields."""
    import hashlib
    import json

    payload = {key: values.get(key) for key in SCOPE_FIELDS if values.get(key) not in (None, "", [])}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]
    return "scope_" + digest


__all__ = [
    "EntityRef", "DocumentScope", "ScopeQuery", "ScopeDecision", "SCOPE_FIELDS", "scope_key_for",
]
