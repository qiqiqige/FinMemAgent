"""Deterministic normalization for company, product, period and document scope."""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .entity_scope_contracts import DocumentScope, EntityRef, ScopeQuery, scope_key_for


_PERIOD_PATTERNS = (
    re.compile(r"(?P<year>19\d{2}|20\d{2})\s*(?:年|年度)?\s*(?P<quarter>[一二三四1234])\s*季度", re.I),
    re.compile(r"(?:FY|财年|年度?)\s*(?P<year>19\d{2}|20\d{2})\s*(?:Q|季度)?\s*(?P<quarter>[1-4])?", re.I),
    re.compile(r"(?P<year>19\d{2}|20\d{2})\s*[-/]?\s*[Qq](?P<quarter>[1-4])"),
    re.compile(r"(?P<year>19\d{2}|20\d{2})\s*(?:年|年度)", re.I),
)
_VERSION_RE = re.compile(r"(?:版本|修订版|修订号|revision|version|v)\s*[:：]?\s*([A-Za-z0-9._-]+)", re.I)


def normalize_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalize_fiscal_period(value: Any) -> Optional[str]:
    if value is None or value == "":
        return None
    text = normalize_text(value)
    if re.fullmatch(r"(?:19|20)\d{2}Q[1-4]", text, re.I):
        return text.upper()
    if re.fullmatch(r"(?:19|20)\d{2}", text):
        return text
    for pattern in _PERIOD_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        year = match.group("year")
        quarter = match.groupdict().get("quarter")
        if quarter:
            quarter = {"一": "1", "二": "2", "三": "3", "四": "4"}.get(quarter, quarter)
            return f"{year}Q{quarter}"
        return year
    return text


def normalize_name(value: Any) -> str:
    text = normalize_text(value)
    text = re.sub(r"[\u3000]", " ", text)
    return text


def _slug(value: str) -> str:
    text = normalize_name(value).casefold()
    text = re.sub(r"[^\w\-\u3400-\u9fff]+", "-", text, flags=re.UNICODE).strip("-")
    return text or "unknown"


def _alias_map(values: Optional[Mapping[str, Any]]) -> Dict[str, Tuple[str, str, List[str]]]:
    result: Dict[str, Tuple[str, str, List[str]]] = {}
    for canonical, raw in (values or {}).items():
        if isinstance(raw, Mapping):
            display = normalize_name(raw.get("display_name", canonical))
            aliases = [display] + [normalize_name(item) for item in raw.get("aliases", [])]
        elif isinstance(raw, (list, tuple, set)):
            display = normalize_name(canonical)
            aliases = [display] + [normalize_name(item) for item in raw]
        else:
            display = normalize_name(str(raw) or canonical)
            aliases = [display, normalize_name(canonical)]
        canonical_id = str(canonical).strip()
        record = (canonical_id, display, list(dict.fromkeys(item for item in aliases if item)))
        for alias in record[2]:
            result[alias.casefold()] = record
    return result


class ScopeNormalizer:
    def __init__(
        self,
        *,
        company_aliases: Optional[Mapping[str, Any]] = None,
        product_aliases: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self.company_aliases = _alias_map(company_aliases)
        self.product_aliases = _alias_map(product_aliases)

    def normalize_entity(
        self,
        entity_type: str,
        value: Any,
        *,
        source: str = "metadata",
        confidence: float = 0.8,
    ) -> Optional[EntityRef]:
        display = normalize_name(value)
        if not display:
            return None
        aliases = self.company_aliases if entity_type == "company" else self.product_aliases if entity_type == "product" else {}
        record = aliases.get(display.casefold())
        if record:
            canonical_id, canonical_display, all_aliases = record
            return EntityRef(entity_type, canonical_id, canonical_display, all_aliases, source, confidence)
        return EntityRef(entity_type, f"{entity_type}:{_slug(display)}", display, [display], source, min(confidence, 0.6))

    def normalize_document_scope(
        self,
        metadata: Optional[Mapping[str, Any]] = None,
        *,
        document_id: Optional[str] = None,
        content_hash: Optional[str] = None,
        source: str = "metadata",
    ) -> DocumentScope:
        values = dict(metadata or {})
        company_value = values.get("company_id") or values.get("company") or values.get("company_name")
        product_value = values.get("product_id") or values.get("product") or values.get("product_name")
        company = self.normalize_entity("company", company_value, source=source) if company_value else None
        product = self.normalize_entity("product", product_value, source=source) if product_value else None
        fiscal = normalize_fiscal_period(values.get("fiscal_year") or values.get("year") or values.get("period"))
        version = normalize_text(values.get("document_version") or values.get("version") or values.get("revision")) or None
        scope = DocumentScope(
            company_id=company.canonical_id if company else normalize_text(values.get("company_id")) or None,
            company_name=company.display_name if company else normalize_name(values.get("company_name") or values.get("company")) or None,
            fiscal_year=fiscal,
            period_start=normalize_text(values.get("period_start")) or None,
            period_end=normalize_text(values.get("period_end")) or None,
            product_id=product.canonical_id if product else normalize_text(values.get("product_id")) or None,
            product_name=product.display_name if product else normalize_name(values.get("product_name") or values.get("product")) or None,
            document_id=normalize_text(document_id or values.get("document_id") or values.get("doc_id")) or None,
            document_version=version,
            domain=normalize_text(values.get("domain")) or None,
            language=normalize_text(values.get("language")) or None,
            content_hash=normalize_text(content_hash or values.get("content_hash")) or None,
            sources={key: source for key in ("company", "product", "fiscal_year", "document_version") if values.get(key) is not None},
        )
        present = [value for value in scope.fields().values() if value]
        scope.scope_confidence = 0.9 if present else 0.0
        scope.scope_key = scope_key_for(scope.fields())
        return scope

    def parse_query(
        self,
        raw_query: str,
        *,
        required: Optional[Mapping[str, Any]] = None,
        preferred: Optional[Mapping[str, Any]] = None,
        excluded: Optional[Mapping[str, Any]] = None,
        allow_unknown: bool = False,
    ) -> ScopeQuery:
        text = normalize_text(raw_query)
        req = dict(required or {})
        trace: List[Dict[str, Any]] = []
        ambiguities: List[str] = []
        period = normalize_fiscal_period(text)
        if period and "fiscal_year" not in req:
            req["fiscal_year"] = period
            trace.append({"field": "fiscal_year", "value": period, "source": "query_regex"})
        version_match = _VERSION_RE.search(text)
        if version_match and "document_version" not in req:
            req["document_version"] = version_match.group(1)
            trace.append({"field": "document_version", "value": version_match.group(1), "source": "query_regex"})
        for field_name, aliases in (("company", self.company_aliases), ("product", self.product_aliases)):
            matches = [record for alias, record in aliases.items() if alias and alias in text.casefold()]
            unique = {record[0]: record for record in matches}
            if len(unique) == 1:
                record = next(iter(unique.values()))
                target = "company_id" if field_name == "company" else "product_id"
                req[target] = record[0]
                trace.append({"field": target, "value": record[0], "source": "alias_match", "display_name": record[1]})
            elif len(unique) > 1:
                ambiguities.append(field_name)
                trace.append({"field": field_name, "source": "alias_match", "candidates": [record[0] for record in unique.values()]})
        normalized_required: Dict[str, Any] = dict(req)
        if "year" in normalized_required and "fiscal_year" not in normalized_required:
            normalized_required["fiscal_year"] = normalize_fiscal_period(normalized_required.pop("year"))
        if "fiscal_year" in normalized_required:
            normalized_required["fiscal_year"] = normalize_fiscal_period(normalized_required["fiscal_year"])
        scope_key = scope_key_for(normalized_required)
        return ScopeQuery(
            raw_query=text,
            required=normalized_required,
            preferred=dict(preferred or {}),
            excluded=dict(excluded or {}),
            allow_unknown=allow_unknown,
            clarification_required=bool(ambiguities),
            scope_key=scope_key,
            ambiguities=ambiguities,
            trace=trace,
        )


def normalize_scope(metadata: Optional[Mapping[str, Any]] = None, **kwargs: Any) -> DocumentScope:
    return ScopeNormalizer().normalize_document_scope(metadata, **kwargs)


def parse_scope_query(raw_query: str, **kwargs: Any) -> ScopeQuery:
    return ScopeNormalizer(**{key: kwargs.pop(key) for key in ("company_aliases", "product_aliases") if key in kwargs}).parse_query(raw_query, **kwargs)


__all__ = [
    "ScopeNormalizer", "normalize_fiscal_period", "normalize_name", "normalize_scope", "parse_scope_query",
]
