"""Scope guards for company, period, product, and document-version isolation."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


_FIELD_ALIASES = {
    "company": "company_name",
    "company_name": "company_name",
    "company_id": "company_id",
    "year": "fiscal_year",
    "fiscal_year": "fiscal_year",
    "period": "fiscal_year",
    "product": "product_name",
    "product_name": "product_name",
    "product_id": "product_id",
    "version": "document_version",
    "document_version": "document_version",
    "document_id": "document_id",
    "doc_id": "document_id",
    "domain": "domain",
    "content_hash": "content_hash",
    "scope_key": "scope_key",
}
_SCOPE_FIELDS = (
    "company_id",
    "company_name",
    "fiscal_year",
    "period_start",
    "period_end",
    "product_id",
    "product_name",
    "document_id",
    "document_version",
    "domain",
    "language",
    "content_hash",
    "scope_key",
)


def _get(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _as_values(value: Any) -> List[Any]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple, set, frozenset)):
        return list(value)
    return [value]


def _normal(value: Any) -> str:
    return " ".join(str(value).strip().casefold().split())


def _same_value(actual: Any, expected: Any) -> bool:
    expected_values = {_normal(item) for item in _as_values(expected)}
    if not expected_values:
        return True
    return any(_normal(item) in expected_values for item in _as_values(actual))


def _scope_values(value: Any) -> Dict[str, Any]:
    """Extract canonical scope fields from a document, hit, or metadata mapping."""
    if value is None:
        return {}
    raw: Dict[str, Any] = {}
    nested = _get(value, "scope", None)
    if nested is not None:
        if isinstance(nested, Mapping):
            raw.update(nested)
        else:
            raw.update({field: _get(nested, field) for field in _SCOPE_FIELDS})
    metadata = _get(value, "metadata", None)
    if isinstance(metadata, Mapping):
        raw.update({key: item for key, item in metadata.items() if item not in (None, "")})
        nested_metadata = metadata.get("scope")
        if isinstance(nested_metadata, Mapping):
            raw.update(nested_metadata)
    for field in _SCOPE_FIELDS:
        item = _get(value, field, None)
        if item not in (None, ""):
            raw[field] = item
    if _get(value, "doc_id", None) not in (None, ""):
        raw.setdefault("document_id", _get(value, "doc_id"))
    normalized: Dict[str, Any] = {}
    for key, item in raw.items():
        canonical = _FIELD_ALIASES.get(str(key), str(key))
        if canonical in _SCOPE_FIELDS and item not in (None, ""):
            normalized[canonical] = item
    return normalized


def _query_parts(query: Any) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], bool, bool, str]:
    required = _get(query, "required", None)
    preferred = _get(query, "preferred", None)
    excluded = _get(query, "excluded", None)
    if required is None and isinstance(query, Mapping):
        required = query.get("filters")
    if required is None:
        required = {}
    if preferred is None:
        preferred = {}
    if excluded is None:
        excluded = {}
    def canonical(values: Any) -> Dict[str, Any]:
        result: Dict[str, Any] = {}
        source = values if isinstance(values, Mapping) else {}
        for key, item in source.items():
            if item in (None, "", [], (), {}):
                continue
            result[_FIELD_ALIASES.get(str(key), str(key))] = item
        return result
    required_fields = canonical(required)
    preferred_fields = canonical(preferred)
    excluded_fields = canonical(excluded)
    if not required_fields and not preferred_fields and not excluded_fields:
        scope = _scope_values(query)
        required_fields = {key: value for key, value in scope.items() if key != "scope_key"}
    allow_unknown = bool(_get(query, "allow_unknown", False))
    clarification_required = bool(_get(query, "clarification_required", False))
    query_key = str(_get(query, "scope_key", "") or "")
    return required_fields, preferred_fields, excluded_fields, allow_unknown, clarification_required, query_key


@dataclass
class ScopeGuardDecision:
    allowed: bool
    reason: str
    matched_fields: List[str] = field(default_factory=list)
    mismatched_fields: List[str] = field(default_factory=list)
    ambiguous_fields: List[str] = field(default_factory=list)
    source_scope_key: str = ""
    query_scope_key: str = ""
    clarification_required: bool = False
    scope: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "matched_fields": list(self.matched_fields),
            "mismatched_fields": list(self.mismatched_fields),
            "ambiguous_fields": list(self.ambiguous_fields),
            "source_scope_key": self.source_scope_key,
            "query_scope_key": self.query_scope_key,
            "clarification_required": self.clarification_required,
            "scope": dict(self.scope),
        }


ScopeDecision = ScopeGuardDecision


@dataclass
class ScopeFilterResult:
    candidates: List[Dict[str, Any]]
    decisions: List[ScopeGuardDecision]
    clarification_required: bool = False
    clarification_reason: str = ""
    trace: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def selected(self) -> List[Dict[str, Any]]:
        return self.candidates

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidates": list(self.candidates),
            "decisions": [decision.to_dict() for decision in self.decisions],
            "clarification_required": self.clarification_required,
            "clarification_reason": self.clarification_reason,
            "trace": list(self.trace),
        }


def decide_scope(candidate: Any, query: Any, *, allow_unknown: Optional[bool] = None) -> ScopeGuardDecision:
    source = _scope_values(candidate)
    required, preferred, excluded, query_allow_unknown, query_clarification, query_key = _query_parts(query)
    use_unknown = query_allow_unknown if allow_unknown is None else bool(allow_unknown)
    matched: List[str] = []
    mismatched: List[str] = []
    ambiguous: List[str] = []
    for field_name, expected in required.items():
        actual = source.get(field_name)
        if actual in (None, "", [], (), {}):
            ambiguous.append(field_name)
        elif _same_value(actual, expected):
            matched.append(field_name)
        else:
            mismatched.append(field_name)
    for field_name, expected in excluded.items():
        actual = source.get(field_name)
        if actual not in (None, "", [], (), {}) and _same_value(actual, expected):
            mismatched.append("excluded:" + field_name)
    if mismatched:
        return ScopeGuardDecision(False, "scope_mismatch", matched, mismatched, ambiguous, str(source.get("scope_key", "")), query_key, False, source)
    if ambiguous and not use_unknown:
        return ScopeGuardDecision(False, "scope_unknown", matched, mismatched, ambiguous, str(source.get("scope_key", "")), query_key, True, source)
    if query_clarification:
        return ScopeGuardDecision(False, "query_requires_clarification", matched, mismatched, ambiguous, str(source.get("scope_key", "")), query_key, True, source)
    preferred_matches = [field_name for field_name, expected in preferred.items() if field_name in source and _same_value(source[field_name], expected)]
    reason = "scope_match" if not preferred or preferred_matches else "required_scope_match"
    if ambiguous and use_unknown:
        reason = "scope_match_with_unknown"
    elif preferred and not preferred_matches:
        reason = "required_scope_match_preferred_miss"
    return ScopeGuardDecision(True, reason, matched + preferred_matches, mismatched, ambiguous, str(source.get("scope_key", "")), query_key, False, source)


def _candidate_payload(candidate: Any) -> Dict[str, Any]:
    if isinstance(candidate, Mapping):
        payload = dict(candidate)
        metadata = dict(payload.get("metadata") or {})
    else:
        payload = {field: _get(candidate, field) for field in ("evidence_id", "doc_id", "page", "text", "parent_id", "table_id", "fact_ids") if _get(candidate, field, None) is not None}
        metadata = dict(_get(candidate, "metadata", {}) or {})
    scope = _scope_values(candidate)
    metadata["scope"] = dict(scope)
    if scope.get("scope_key"):
        metadata["scope_key"] = scope["scope_key"]
    payload["metadata"] = metadata
    evidence_id = str(payload.get("evidence_id") or payload.get("id") or "")
    citation = dict(payload.get("citation") or {})
    citation.setdefault("evidence_id", evidence_id)
    citation.setdefault("locator", evidence_id)
    citation.setdefault("doc_id", payload.get("doc_id", scope.get("document_id", "")))
    citation.setdefault("page", payload.get("page"))
    citation.setdefault("quote", str(payload.get("text", ""))[:800])
    payload["citation"] = citation
    return payload


class ScopeGuard:
    def __init__(self, *, allow_unknown: bool = False, max_candidates: int = 32) -> None:
        self.allow_unknown = bool(allow_unknown)
        self.max_candidates = max(1, int(max_candidates))

    def decide(self, candidate: Any, query: Any, *, allow_unknown: Optional[bool] = None) -> ScopeGuardDecision:
        return decide_scope(candidate, query, allow_unknown=self.allow_unknown if allow_unknown is None else allow_unknown)

    def filter_with_trace(self, candidates: Iterable[Any], query: Any, *, allow_unknown: Optional[bool] = None) -> ScopeFilterResult:
        rows = list(candidates)[: self.max_candidates]
        decisions: List[ScopeGuardDecision] = []
        selected: List[Dict[str, Any]] = []
        for candidate in rows:
            decision = self.decide(candidate, query, allow_unknown=allow_unknown)
            decisions.append(decision)
            if decision.allowed:
                selected.append(_candidate_payload(candidate))
        scope_signatures = set()
        for candidate in rows:
            values = _scope_values(candidate)
            signature = tuple(
                (field, _normal(values.get(field)))
                for field in ("company_id", "company_name", "fiscal_year", "product_id", "product_name", "document_version", "domain")
                if values.get(field) not in (None, "", [], (), {})
            )
            if signature:
                scope_signatures.add(signature)
        required, _, _, _, query_clarification, _ = _query_parts(query)
        clarification = query_clarification
        clarification_reason = "query_requires_clarification" if query_clarification else ""
        if any(decision.clarification_required for decision in decisions):
            clarification = True
            clarification_reason = clarification_reason or "scope_unknown"
        if not required and len(scope_signatures) > 1:
            clarification = True
            clarification_reason = "multiple_scope_candidates"
        trace = [{"scope_key": decision.source_scope_key, "allowed": decision.allowed, "reason": decision.reason, "mismatched_fields": decision.mismatched_fields, "ambiguous_fields": decision.ambiguous_fields} for decision in decisions]
        return ScopeFilterResult(selected, decisions, clarification, clarification_reason, trace)

    def filter(self, candidates: Iterable[Any], query: Any, *, allow_unknown: Optional[bool] = None) -> List[Dict[str, Any]]:
        return self.filter_with_trace(candidates, query, allow_unknown=allow_unknown).candidates

    apply = filter
    guard = filter_with_trace

    def related(self, child: Any, parent: Any, *, query: Any = None) -> ScopeGuardDecision:
        child_scope = _scope_values(child)
        parent_scope = _scope_values(parent)
        if child_scope.get("scope_key") and parent_scope.get("scope_key") and child_scope["scope_key"] != parent_scope["scope_key"]:
            return ScopeGuardDecision(False, "related_scope_mismatch", [], ["scope_key"], [], str(parent_scope.get("scope_key")), str(child_scope.get("scope_key")), False, parent_scope)
        if query is not None:
            return self.decide(parent, query)
        return ScopeGuardDecision(True, "related_scope_match", list(child_scope.keys()), [], [], str(parent_scope.get("scope_key", "")), str(child_scope.get("scope_key", "")), False, parent_scope)

    guard_parent = related
    guard_table = related


def filter_by_scope(candidates: Iterable[Any], query: Any, *, allow_unknown: bool = False, max_candidates: int = 32) -> List[Dict[str, Any]]:
    return ScopeGuard(allow_unknown=allow_unknown, max_candidates=max_candidates).filter(candidates, query)


def scope_decision(candidate: Any, query: Any, *, allow_unknown: bool = False) -> ScopeGuardDecision:
    return decide_scope(candidate, query, allow_unknown=allow_unknown)


def scope_compatible(child: Any, parent: Any) -> bool:
    return ScopeGuard().related(child, parent).allowed


__all__ = [
    "ScopeDecision",
    "ScopeGuardDecision",
    "ScopeFilterResult",
    "ScopeGuard",
    "decide_scope",
    "scope_decision",
    "filter_by_scope",
    "scope_compatible",
]
