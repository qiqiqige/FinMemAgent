"""Structured metadata retrieval channel with explainable field matching."""
from __future__ import annotations

import re
from typing import Any, Iterable, List, Mapping, Optional, Sequence, Tuple

from backend.app.document.models import DocumentChunk
from backend.app.retrieval.hybrid_contracts import (
    ChannelHit,
    RetrievalQuery,
    matches_filters,
    normalize_metadata,
)


def _as_query(value: RetrievalQuery | Mapping[str, Any]) -> RetrievalQuery:
    return value if isinstance(value, RetrievalQuery) else RetrievalQuery.from_dict(value)


def _chunk_values(chunk: DocumentChunk | Mapping[str, Any]) -> Tuple[str, str, int, str, str, List[str], dict]:
    if isinstance(chunk, DocumentChunk):
        return (
            chunk.evidence_id,
            chunk.doc_id,
            chunk.page,
            chunk.text,
            chunk.kind,
            list(chunk.fact_ids),
            normalize_metadata({**chunk.metadata, "domain": chunk.metadata.get("domain", "")}),
        )
    raw = dict(chunk)
    metadata = dict(raw.get("metadata") or {})
    if raw.get("table_id") and "table_id" not in metadata:
        metadata["table_id"] = raw["table_id"]
    return (
        str(raw.get("evidence_id", raw.get("id", ""))),
        str(raw.get("doc_id", "")),
        int(raw.get("page", 0) or 0),
        str(raw.get("text", "")),
        str(raw.get("kind", "paragraph")),
        [str(item) for item in raw.get("fact_ids", []) or []],
        normalize_metadata(metadata),
    )


def _query_terms(query: RetrievalQuery) -> List[str]:
    text = " ".join([query.raw_query] + query.expanded_queries + list(query.options.values()))
    return [item.casefold() for item in re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]{1,4}", text) if item.strip()]


class StructuredChannel:
    """Ranks chunks by explicit metadata equality and table structure."""

    name = "structured"

    def __init__(self, chunks: Optional[Iterable[DocumentChunk | Mapping[str, Any]]] = None) -> None:
        self._chunks: List[DocumentChunk | Mapping[str, Any]] = list(chunks or [])

    def add(self, chunks: Iterable[DocumentChunk | Mapping[str, Any]]) -> None:
        self._chunks.extend(chunks)

    def search(
        self,
        query: RetrievalQuery | Mapping[str, Any],
        chunks: Optional[Iterable[DocumentChunk | Mapping[str, Any]]] = None,
        *,
        top_k: Optional[int] = None,
    ) -> List[ChannelHit]:
        request = _as_query(query)
        source = list(chunks) if chunks is not None else self._chunks
        limit = top_k or request.per_channel_k
        terms = _query_terms(request)
        scored: List[Tuple[float, ChannelHit]] = []
        for chunk in source:
            evidence_id, doc_id, page, text, kind, fact_ids, fields = _chunk_values(chunk)
            if not evidence_id:
                continue
            if request.doc_ids and doc_id not in request.doc_ids:
                continue
            if request.table_only and kind != "table" and not fields.get("table_id"):
                continue
            if not matches_filters(fields, request.filters):
                continue
            score, reasons = self._score(fields, text, kind, terms, request.filters)
            if score <= 0.0:
                continue
            raw_metadata = dict(getattr(chunk, "metadata", {}) or {}) if isinstance(chunk, DocumentChunk) else dict(chunk.get("metadata") or {})
            raw_metadata.update(fields)
            hit = ChannelHit(
                evidence_id=evidence_id,
                doc_id=doc_id,
                page=page,
                channel=self.name,
                raw_score=score,
                normalized_score=min(1.0, score),
                query_variant=request.raw_query,
                parent_id=getattr(chunk, "parent_id", None) if isinstance(chunk, DocumentChunk) else chunk.get("parent_id"),
                table_id=getattr(chunk, "table_id", None) if isinstance(chunk, DocumentChunk) else chunk.get("table_id") or fields.get("table_id"),
                fact_ids=fact_ids,
                text=text,
                metadata={**raw_metadata, "structured_match_reasons": reasons},
            )
            scored.append((score, hit))
        scored.sort(key=lambda item: (item[0], item[1].evidence_id), reverse=True)
        if not scored:
            return []
        max_score = scored[0][0] or 1.0
        for _, hit in scored:
            hit.normalized_score = min(1.0, hit.raw_score / max_score)
        return [hit for _, hit in scored[: max(1, int(limit))]]

    @staticmethod
    def _score(fields: Mapping[str, Any], text: str, kind: str, terms: Sequence[str], filters: Mapping[str, Any]) -> Tuple[float, List[str]]:
        reasons: List[str] = []
        score = 0.0
        matched_filters = 0
        for key, expected in filters.items():
            if key in fields and matches_filters({key: fields[key]}, {key: expected}):
                matched_filters += 1
                reasons.append(f"filter:{key}")
        if matched_filters:
            score += 0.55 + min(0.25, matched_filters * 0.05)
        searchable = " ".join(str(value) for value in fields.values()).casefold()
        text_norm = text.casefold()
        term_matches = sum(1 for term in terms if term in searchable or term in text_norm)
        if term_matches:
            score += min(0.25, term_matches * 0.04)
            reasons.append(f"term_matches:{term_matches}")
        if kind == "table" or fields.get("table_id"):
            score += 0.15
            reasons.append("table_structure")
        if not score and fields:
            score = 0.1
            reasons.append("metadata_presence")
        return min(1.0, score), reasons


def structured_search(
    chunks: Iterable[DocumentChunk | Mapping[str, Any]],
    query: RetrievalQuery | Mapping[str, Any],
    *,
    top_k: Optional[int] = None,
) -> List[ChannelHit]:
    return StructuredChannel(chunks).search(query, top_k=top_k)


__all__ = ["StructuredChannel", "structured_search"]
