"""Explainable BM25, vector, and structured evidence fusion.

The service accepts the existing lexical index and optional vector/structured
adapters by duck typing. It keeps channel scores and failures in the returned
candidate so the verifier and trace UI can inspect the retrieval decision.
"""
from __future__ import annotations

import math
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field, is_dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from backend.app.retrieval.index import QueryPlan, build_query_plan


@dataclass
class ChannelHit:
    evidence_id: str
    doc_id: str = ""
    page: Optional[int] = None
    text: str = ""
    parent_id: Optional[str] = None
    table_id: Optional[str] = None
    channel: str = "unknown"
    raw_score: float = 0.0
    normalized_score: float = 0.0
    query_variant: str = ""
    option_key: Optional[str] = None
    fact_ids: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    citation: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FusedEvidence:
    evidence_id: str
    doc_id: str = ""
    page: Optional[int] = None
    text: str = ""
    parent_id: Optional[str] = None
    table_id: Optional[str] = None
    fused_score: float = 0.0
    channel_scores: Dict[str, float] = field(default_factory=dict)
    channels: List[str] = field(default_factory=list)
    fact_ids: List[str] = field(default_factory=list)
    option_keys: List[str] = field(default_factory=list)
    citation: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    trace: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _value(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _as_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "model_dump"):
        try:
            return dict(value.model_dump(mode="json"))
        except TypeError:
            return dict(value.model_dump())
    if is_dataclass(value):
        return asdict(value)
    return {
        key: getattr(value, key)
        for key in ("evidence_id", "doc_id", "page", "text", "parent_id", "table_id", "fact_ids", "metadata", "citation", "support_score")
        if hasattr(value, key)
    }


def _hit_from(value: Any, *, channel: str, query_variant: str = "", option_key: Optional[str] = None) -> ChannelHit:
    item = value[0] if isinstance(value, (tuple, list)) and len(value) == 2 and not isinstance(value[0], str) else value
    score = value[1] if isinstance(value, (tuple, list)) and len(value) == 2 and isinstance(value[1], (int, float)) else None
    raw = _as_dict(item)
    if score is None:
        score = raw.get("raw_score", raw.get("score", raw.get("support_score", 0.0)))
    evidence_id = str(raw.get("evidence_id") or raw.get("chunk_id") or raw.get("id") or "")
    text = str(raw.get("text") or raw.get("quote") or "")
    metadata = dict(raw.get("metadata") or {})
    citation = dict(raw.get("citation") or {})
    if not evidence_id:
        evidence_id = str(citation.get("evidence_id") or citation.get("locator") or "")
    doc_id = str(raw.get("doc_id") or metadata.get("doc_id") or citation.get("doc_id") or "")
    page = raw.get("page", metadata.get("page", citation.get("page")))
    fact_ids = list(raw.get("fact_ids") or metadata.get("fact_ids") or [])
    table_id = raw.get("table_id") or metadata.get("table_id")
    parent_id = raw.get("parent_id") or metadata.get("parent_id")
    citation = dict(citation)
    citation.setdefault("evidence_id", evidence_id)
    citation.setdefault("locator", evidence_id)
    citation.setdefault("doc_id", doc_id)
    citation.setdefault("page", page)
    citation.setdefault("quote", text[:800])
    return ChannelHit(
        evidence_id=evidence_id or f"{channel}:{hash(text)}",
        doc_id=doc_id,
        page=int(page) if page is not None and str(page).isdigit() else page,
        text=text,
        parent_id=parent_id,
        table_id=table_id,
        channel=channel,
        raw_score=float(score or 0.0),
        query_variant=query_variant,
        option_key=option_key or raw.get("option_key") or metadata.get("option_key"),
        fact_ids=[str(item) for item in fact_ids],
        metadata=metadata,
        citation=citation,
    )


def normalize_scores(hits: Sequence[ChannelHit]) -> List[ChannelHit]:
    if not hits:
        return []
    values = [float(hit.raw_score) for hit in hits]
    low, high = min(values), max(values)
    for hit in hits:
        hit.normalized_score = 1.0 if high == low and high > 0 else ((hit.raw_score - low) / (high - low) if high > low else 0.0)
    return list(hits)


def rrf_fuse(channel_hits: Mapping[str, Sequence[ChannelHit]], *, weights: Optional[Mapping[str, float]] = None, rrf_k: int = 60, top_k: Optional[int] = None) -> List[FusedEvidence]:
    weights = dict(weights or {})
    grouped: Dict[str, FusedEvidence] = {}
    for channel, raw_hits in channel_hits.items():
        hits = normalize_scores(list(raw_hits))
        hits.sort(key=lambda hit: (hit.raw_score, hit.evidence_id), reverse=True)
        weight = float(weights.get(channel, 1.0))
        for rank, hit in enumerate(hits, start=1):
            contribution = weight / float(rrf_k + rank)
            fused = grouped.get(hit.evidence_id)
            if fused is None:
                fused = FusedEvidence(
                    evidence_id=hit.evidence_id,
                    doc_id=hit.doc_id,
                    page=hit.page,
                    text=hit.text,
                    parent_id=hit.parent_id,
                    table_id=hit.table_id,
                    citation=dict(hit.citation),
                    metadata=dict(hit.metadata),
                )
                grouped[hit.evidence_id] = fused
            fused.fused_score += contribution
            fused.channel_scores[channel] = max(fused.channel_scores.get(channel, 0.0), hit.normalized_score)
            if channel not in fused.channels:
                fused.channels.append(channel)
            for fact_id in hit.fact_ids:
                if fact_id not in fused.fact_ids:
                    fused.fact_ids.append(fact_id)
            if hit.option_key and hit.option_key not in fused.option_keys:
                fused.option_keys.append(hit.option_key)
            fused.metadata.setdefault("query_variants", []).append(hit.query_variant)
    ordered = sorted(grouped.values(), key=lambda item: (item.fused_score, item.evidence_id), reverse=True)
    return ordered[:top_k] if top_k else ordered


def deduplicate_hits(hits: Iterable[ChannelHit]) -> List[ChannelHit]:
    seen: Dict[str, ChannelHit] = {}
    for hit in hits:
        previous = seen.get(hit.evidence_id)
        if previous is None or hit.raw_score > previous.raw_score:
            seen[hit.evidence_id] = hit
    return list(seen.values())


class HybridRetrievalService:
    def __init__(self, *, lexical: Any = None, vector: Any = None, structured: Any = None, channel_weights: Optional[Mapping[str, float]] = None, rrf_k: int = 60, max_per_doc: int = 3) -> None:
        self.lexical = lexical
        self.vector = vector
        self.structured = structured
        self.channel_weights = dict(channel_weights or {"bm25": 1.0, "vector": 1.0, "structured": 0.8})
        self.rrf_k = max(1, int(rrf_k))
        self.max_per_doc = max(1, int(max_per_doc))
        self.last_trace: Dict[str, Any] = {}

    def _search_lexical(self, query: str, *, filters: Mapping[str, Any], options: Mapping[str, str], top_k: int, doc_ids: Sequence[str], table_only: bool) -> List[ChannelHit]:
        if self.lexical is None:
            return []
        query_plan = build_query_plan(query, options=dict(options), doc_ids=doc_ids, table_only=table_only)
        if hasattr(self.lexical, "search"):
            try:
                raw_hits = self.lexical.search(query_plan, top_k=top_k)
            except (TypeError, AttributeError):
                raw_hits = self.lexical.search(query, doc_ids=doc_ids, options=dict(options), top_k=top_k, table_only=table_only)
        else:
            raw_hits = self.lexical(query)
        return [_hit_from(hit, channel="bm25", query_variant=query) for hit in (raw_hits or [])]

    def _search_vector(self, query: str, *, filters: Mapping[str, Any], top_k: int, doc_ids: Sequence[str]) -> List[ChannelHit]:
        if self.vector is None:
            return []
        adapter = self.vector
        if callable(adapter):
            raw_hits = adapter(query, top_k=top_k, doc_ids=doc_ids, filters=dict(filters))
        elif hasattr(adapter, "search"):
            try:
                raw_hits = adapter.search(query, top_k=top_k, doc_ids=doc_ids, filters=dict(filters))
            except TypeError:
                raw_hits = adapter.search(query, top_k=top_k, doc_ids=doc_ids)
        elif hasattr(adapter, "query"):
            raw_hits = adapter.query(query, top_k=top_k)
        else:
            raw_hits = []
        return [_hit_from(hit, channel="vector", query_variant=query) for hit in (raw_hits or [])]

    def _search_structured(self, query: str, *, filters: Mapping[str, Any], top_k: int, doc_ids: Sequence[str], table_only: bool) -> List[ChannelHit]:
        if self.structured is None:
            return []
        adapter = self.structured
        if hasattr(adapter, "search"):
            try:
                raw_hits = adapter.search(query=query, filters=dict(filters), top_k=top_k, doc_ids=doc_ids, table_only=table_only)
            except TypeError:
                try:
                    from backend.app.retrieval.hybrid_contracts import RetrievalQuery

                    request = RetrievalQuery(
                        raw_query=query,
                        filters=dict(filters),
                        doc_ids=list(doc_ids),
                        top_k=top_k,
                        per_channel_k=top_k,
                        table_only=table_only,
                    )
                    raw_hits = adapter.search(request, top_k=top_k)
                except TypeError:
                    raw_hits = adapter.search(filters=dict(filters), top_k=top_k)
        elif callable(adapter):
            raw_hits = adapter(query=query, filters=dict(filters), top_k=top_k)
        else:
            raw_hits = adapter or []
        return [_hit_from(hit, channel="structured", query_variant=query) for hit in (raw_hits or [])]

    def search(self, query: Any, *, doc_ids: Optional[Sequence[str]] = None, filters: Optional[Mapping[str, Any]] = None, options: Optional[Mapping[str, str]] = None, top_k: int = 8, per_channel_k: int = 24, min_support_score: float = 0.0, max_per_doc: Optional[int] = None, request_id: str = "", trace_id: str = "") -> List[Dict[str, Any]]:
        raw_query = str(_value(query, "raw_query", query))
        query_filters = dict(filters or _value(query, "filters", {}) or {})
        query_doc_ids = tuple(doc_ids or _value(query, "doc_ids", ()) or ())
        query_options = dict(options or _value(query, "options", {}) or {})
        table_only = bool(query_filters.get("table_only", _value(query, "table_only", False)))
        channel_hits: Dict[str, List[ChannelHit]] = {}
        trace: Dict[str, Any] = {"request_id": request_id, "trace_id": trace_id, "query": raw_query, "filters": query_filters, "channels": {}, "fallbacks": []}
        for channel, callback in (("bm25", lambda: self._search_lexical(raw_query, filters=query_filters, options=query_options, top_k=per_channel_k, doc_ids=query_doc_ids, table_only=table_only)), ("vector", lambda: self._search_vector(raw_query, filters=query_filters, top_k=per_channel_k, doc_ids=query_doc_ids)), ("structured", lambda: self._search_structured(raw_query, filters=query_filters, top_k=per_channel_k, doc_ids=query_doc_ids, table_only=table_only))):
            started = time.perf_counter()
            try:
                hits = callback()
                if query_doc_ids:
                    hits = [hit for hit in hits if not hit.doc_id or hit.doc_id in query_doc_ids]
                channel_hits[channel] = hits
                trace["channels"][channel] = {"hit_count": len(hits), "latency_ms": round((time.perf_counter() - started) * 1000, 3), "status": "ok", "evidence_ids": [hit.evidence_id for hit in hits]}
            except Exception as exc:
                channel_hits[channel] = []
                trace["channels"][channel] = {"hit_count": 0, "latency_ms": round((time.perf_counter() - started) * 1000, 3), "status": "error", "error": f"{type(exc).__name__}: {exc}"}
                trace["fallbacks"].append(f"{channel}_unavailable")
        fused = rrf_fuse(channel_hits, weights=self.channel_weights, rrf_k=self.rrf_k)
        selected: List[FusedEvidence] = []
        per_doc: Dict[str, int] = defaultdict(int)
        doc_limit = max_per_doc or self.max_per_doc
        for item in fused:
            if item.fused_score < min_support_score:
                continue
            if item.doc_id and per_doc[item.doc_id] >= doc_limit:
                continue
            per_doc[item.doc_id] += 1
            item.trace = trace
            selected.append(item)
            if len(selected) >= max(1, int(top_k)):
                break
        trace["fused_count"] = len(fused)
        trace["selected_count"] = len(selected)
        trace["document_coverage"] = len({item.doc_id for item in selected if item.doc_id})
        self.last_trace = trace
        output: List[Dict[str, Any]] = []
        for item in selected:
            payload = item.to_dict()
            payload["support_score"] = min(1.0, item.fused_score * float(self.rrf_k + 1))
            payload["metadata"] = {**payload.get("metadata", {}), "retrieval_trace": trace}
            output.append(payload)
        return output

    def search_options(self, question: str, options: Mapping[str, str], *, top_k_each: int = 4, **kwargs: Any) -> List[Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        for option_key, option_text in sorted(options.items()):
            hits = self.search(question + " " + str(option_text), options={option_key: str(option_text)}, top_k=top_k_each, **kwargs)
            for hit in hits:
                hit = dict(hit)
                hit.setdefault("option_keys", []).append(option_key)
                hit.setdefault("metadata", {})["option_key"] = option_key
                previous = merged.get(hit.get("evidence_id"))
                if previous is None or hit.get("fused_score", 0.0) > previous.get("fused_score", 0.0):
                    merged[hit.get("evidence_id")] = hit
        return sorted(merged.values(), key=lambda item: (item.get("fused_score", 0.0), item.get("evidence_id", "")), reverse=True)


HybridRetriever = HybridRetrievalService
HybridRetrieval = HybridRetrievalService


def hybrid_search(query: Any, *, lexical: Any = None, vector: Any = None, structured: Any = None, **kwargs: Any) -> List[Dict[str, Any]]:
    """Convenience entry point for one-shot hybrid retrieval."""
    return HybridRetrievalService(lexical=lexical, vector=vector, structured=structured).search(query, **kwargs)

__all__ = ["ChannelHit", "FusedEvidence", "HybridRetrievalService", "HybridRetriever", "HybridRetrieval", "normalize_scores", "rrf_fuse", "deduplicate_hits", "hybrid_search"]
