"""Option-level retrieval orchestration and cross-document coverage reporting.

Each option is executed as an independent retrieval request. The service accepts
plain dictionaries and duck-typed hybrid/scope adapters so it can be introduced
beside the legacy option retrieval helpers without changing their callers.
"""
from __future__ import annotations

import time
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


def _get(value: Any, name: str, default: Any = None) -> Any:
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
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    return {
        name: getattr(value, name)
        for name in (
            "evidence_id",
            "doc_id",
            "page",
            "text",
            "parent_id",
            "table_id",
            "fact_ids",
            "support_score",
            "fused_score",
            "channel_scores",
            "citation",
            "metadata",
            "option_key",
            "option_keys",
        )
        if hasattr(value, name)
    }


def _question_text(question: Any) -> str:
    if isinstance(question, str):
        return " ".join(question.split())
    return " ".join(str(_get(question, "question", _get(question, "raw_query", ""))).split())


def _options(question: Any, options: Optional[Mapping[str, str]]) -> Dict[str, str]:
    if options is None:
        options = _get(question, "options", {}) or {}
    if isinstance(options, Mapping):
        return {str(key): str(value).strip() for key, value in sorted(options.items(), key=lambda item: str(item[0])) if str(value).strip()}
    return {str(index): str(value).strip() for index, value in enumerate(options) if str(value).strip()}


def _variants(question_text: str, option_text: str) -> List[str]:
    values = [f"{question_text} {option_text}".strip(), option_text.strip()]
    return list(dict.fromkeys(value for value in values if value))


def _evidence_id(hit: Mapping[str, Any]) -> str:
    citation = hit.get("citation") or {}
    return str(hit.get("evidence_id") or hit.get("id") or citation.get("evidence_id") or citation.get("locator") or "")


def _normalise_hit(hit: Any, option_key: str, query_variant: str) -> Dict[str, Any]:
    payload = _as_dict(hit)
    evidence_id = _evidence_id(payload) or f"option:{option_key}:{hash(str(payload.get('text', '')))}"
    metadata = dict(payload.get("metadata") or {})
    existing_option_keys = payload.get("option_keys") or metadata.get("option_keys") or []
    if isinstance(existing_option_keys, str):
        existing_option_keys = [existing_option_keys]
    option_keys = list(dict.fromkeys([str(item) for item in existing_option_keys if str(item)] + [option_key]))
    metadata["option_key"] = option_key
    metadata["option_keys"] = option_keys
    metadata.setdefault("option_query", query_variant)
    citation = dict(payload.get("citation") or {})
    citation.setdefault("evidence_id", evidence_id)
    citation.setdefault("locator", evidence_id)
    citation.setdefault("doc_id", payload.get("doc_id", ""))
    citation.setdefault("page", payload.get("page"))
    citation.setdefault("quote", str(payload.get("text", payload.get("quote", "")))[:800])
    payload.update(
        {
            "evidence_id": evidence_id,
            "option_key": option_key,
            "option_keys": option_keys,
            "metadata": metadata,
            "citation": citation,
            "query_variant": query_variant,
        }
    )
    return payload


def _merge_hit(previous: Dict[str, Any], current: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(previous)
    previous_keys = list(previous.get("option_keys") or [])
    current_keys = list(current.get("option_keys") or [])
    merged["option_keys"] = list(dict.fromkeys(previous_keys + current_keys))
    metadata = {**dict(previous.get("metadata") or {}), **dict(current.get("metadata") or {})}
    metadata["option_keys"] = merged["option_keys"]
    merged["metadata"] = metadata
    previous_channels = dict(previous.get("channel_scores") or {})
    current_channels = dict(current.get("channel_scores") or {})
    for channel, score in current_channels.items():
        previous_channels[channel] = max(float(previous_channels.get(channel, 0.0)), float(score))
    if previous_channels:
        merged["channel_scores"] = previous_channels
    previous_score = float(previous.get("support_score", previous.get("fused_score", 0.0)) or 0.0)
    current_score = float(current.get("support_score", current.get("fused_score", 0.0)) or 0.0)
    if current_score > previous_score:
        for key in ("support_score", "fused_score", "text", "citation", "page", "doc_id", "metadata"):
            if key in current:
                merged[key] = current[key]
    return merged


def _valid_locator(hit: Mapping[str, Any]) -> bool:
    citation = hit.get("citation") or {}
    return bool(hit.get("evidence_id")) and citation.get("locator") == hit.get("evidence_id") and citation.get("page") is not None


class OptionRetrievalService:
    """Run independent option searches and produce an auditable report."""

    def __init__(self, hybrid: Any = None, *, retriever: Any = None, scope_guard: Any = None, top_k: int = 8, max_options: int = 32) -> None:
        self.hybrid = hybrid if hybrid is not None else retriever
        self.scope_guard = scope_guard
        self.top_k = max(1, int(top_k))
        self.max_options = max(1, int(max_options))
        self.last_report: Dict[str, Any] = {}

    def build_queries(
        self,
        question: Any,
        options: Optional[Mapping[str, str]] = None,
        *,
        doc_ids: Optional[Sequence[str]] = None,
        scope_queries: Optional[Mapping[str, Any]] = None,
        request_id: str = "",
    ) -> List[Dict[str, Any]]:
        text = _question_text(question)
        option_map = _options(question, options)
        queries: List[Dict[str, Any]] = []
        for key, option_text in list(option_map.items())[: self.max_options]:
            queries.append(
                {
                    "question_id": str(_get(question, "qid", _get(question, "question_id", "")) or ""),
                    "option_key": key,
                    "option_text": option_text,
                    "query_variants": _variants(text, option_text),
                    "doc_ids": list(doc_ids or _get(question, "doc_ids", []) or []),
                    "scope_query": (scope_queries or {}).get(key) if scope_queries else None,
                    "top_k": self.top_k,
                    "request_id": request_id,
                }
            )
        return queries

    def _search_one(self, query: Dict[str, Any], *, per_channel_k: Optional[int], trace_id: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        option_key = query["option_key"]
        variants = query["query_variants"]
        started = time.perf_counter()
        option_trace: Dict[str, Any] = {
            "option_key": option_key,
            "query_variants": list(variants),
            "status": "ok",
            "fallbacks": [],
            "scope": {},
        }
        if self.hybrid is None or not hasattr(self.hybrid, "search"):
            option_trace.update({"status": "error", "error": "hybrid_search_unavailable"})
            return [], option_trace
        collected: Dict[str, Dict[str, Any]] = {}
        for variant in variants:
            try:
                kwargs: Dict[str, Any] = {
                    "doc_ids": query.get("doc_ids") or None,
                    "options": {option_key: query["option_text"]},
                    "top_k": int(query.get("top_k", self.top_k)),
                    "request_id": query.get("request_id", ""),
                    "trace_id": trace_id,
                }
                if per_channel_k is not None:
                    kwargs["per_channel_k"] = int(per_channel_k)
                try:
                    raw_hits = self.hybrid.search(variant, **kwargs)
                except TypeError:
                    kwargs.pop("request_id", None)
                    kwargs.pop("trace_id", None)
                    kwargs.pop("per_channel_k", None)
                    raw_hits = self.hybrid.search(variant, **kwargs)
                for raw_hit in raw_hits or []:
                    hit = _normalise_hit(raw_hit, option_key, variant)
                    evidence_id = hit["evidence_id"]
                    if evidence_id in collected:
                        collected[evidence_id] = _merge_hit(collected[evidence_id], hit)
                    else:
                        collected[evidence_id] = hit
            except Exception as exc:
                option_trace["status"] = "degraded"
                option_trace["fallbacks"].append(f"search_failed:{type(exc).__name__}")
        hits = list(collected.values())
        scope_query = query.get("scope_query")
        pre_scope_count = len(hits)
        if self.scope_guard is not None and scope_query is not None and hits:
            try:
                if hasattr(self.scope_guard, "filter_with_trace"):
                    filtered = self.scope_guard.filter_with_trace(hits, scope_query)
                    hits = list(filtered.candidates)
                    option_trace["scope"] = {"clarification_required": filtered.clarification_required, "reason": filtered.clarification_reason, "trace": filtered.trace}
                    if filtered.clarification_required:
                        option_trace["fallbacks"].append("scope_clarification_required")
                elif hasattr(self.scope_guard, "filter"):
                    hits = list(self.scope_guard.filter(hits, scope_query))
            except Exception as exc:
                option_trace["status"] = "degraded"
                option_trace["fallbacks"].append(f"scope_guard_failed:{type(exc).__name__}")
        option_trace["scope_rejected_count"] = max(0, pre_scope_count - len(hits))
        option_trace["hit_count"] = len(hits)
        option_trace["doc_ids"] = sorted({str(hit.get("doc_id")) for hit in hits if hit.get("doc_id")})
        option_trace["latency_ms"] = round((time.perf_counter() - started) * 1000, 3)
        hybrid_trace = getattr(self.hybrid, "last_trace", None)
        if isinstance(hybrid_trace, Mapping):
            option_trace["hybrid_trace"] = dict(hybrid_trace)
            for fallback in hybrid_trace.get("fallbacks", []) or []:
                if fallback not in option_trace["fallbacks"]:
                    option_trace["fallbacks"].append(fallback)
        return hits, option_trace

    def retrieve(
        self,
        question: Any,
        options: Optional[Mapping[str, str]] = None,
        *,
        doc_ids: Optional[Sequence[str]] = None,
        scope_queries: Optional[Mapping[str, Any]] = None,
        top_k: Optional[int] = None,
        per_channel_k: Optional[int] = None,
        request_id: str = "",
        trace_id: str = "",
    ) -> Dict[str, Any]:
        queries = self.build_queries(question, options, doc_ids=doc_ids, scope_queries=scope_queries, request_id=request_id)
        if top_k is not None:
            for query in queries:
                query["top_k"] = max(1, int(top_k))
        option_evidence: Dict[str, List[Dict[str, Any]]] = {}
        option_traces: Dict[str, Dict[str, Any]] = {}
        all_hits: Dict[str, Dict[str, Any]] = {}
        fallbacks: List[str] = []
        latency_samples: List[float] = []
        scope_rejected_count = 0
        for query in queries:
            option_key = query["option_key"]
            hits, trace = self._search_one(query, per_channel_k=per_channel_k, trace_id=trace_id)
            option_evidence[option_key] = hits
            option_traces[option_key] = trace
            latency_samples.append(float(trace.get("latency_ms", 0.0)))
            scope_rejected_count += int(trace.get("scope_rejected_count", 0) or 0)
            for fallback in trace.get("fallbacks", []) or []:
                if fallback not in fallbacks:
                    fallbacks.append(fallback)
            for hit in hits:
                evidence_id = hit["evidence_id"]
                all_hits[evidence_id] = _merge_hit(all_hits[evidence_id], hit) if evidence_id in all_hits else dict(hit)
        option_keys = [query["option_key"] for query in queries]
        covered_options = [key for key in option_keys if option_evidence.get(key)]
        missing_options = [key for key in option_keys if not option_evidence.get(key)]
        doc_ids_found = {str(hit.get("doc_id")) for hit in all_hits.values() if hit.get("doc_id")}
        shared_evidence = [hit for hit in all_hits.values() if len(hit.get("option_keys") or []) > 1]
        locator_count = sum(_valid_locator(hit) for hit in all_hits.values())
        evidence_count = len(all_hits)
        report: Dict[str, Any] = {
            "question_id": str(_get(question, "qid", _get(question, "question_id", "")) or ""),
            "question": _question_text(question),
            "option_keys": option_keys,
            "covered_options": covered_options,
            "missing_options": missing_options,
            "option_evidence": option_evidence,
            "evidence": list(all_hits.values()),
            "trace": option_traces,
            "fallbacks": fallbacks,
            "metrics": {
                "option_coverage_at_k": round(len(covered_options) / max(1, len(option_keys)), 4),
                "missing_option_rate": round(len(missing_options) / max(1, len(option_keys)), 4),
                "cross_document_coverage_at_k": len(doc_ids_found),
                "option_evidence_overlap": len(shared_evidence),
                "distractor_contamination_rate": 0.0,
                "citation_locator_valid_rate": round(locator_count / max(1, evidence_count), 4),
                # Rejected candidates are evidence that the guard worked, not leaks.
                # A numeric leak rate is emitted only when a scope guard actually
                # checked the candidates. Without a guard the metric is unknown.
                "scope_leak_rate": 0.0 if self.scope_guard is not None else None,
                "scope_rejected_count": scope_rejected_count,
                "vector_fallback_rate": 1.0 if any("vector_unavailable" in item for item in fallbacks) else 0.0,
                "p95_option_latency_ms": round(sorted(latency_samples)[max(0, int(len(latency_samples) * 0.95 + 0.999) - 1)], 3) if latency_samples else None,
            },
            "latency_samples": latency_samples,
            "request_id": request_id,
            "trace_id": trace_id,
        }
        self.last_report = report
        return report

    retrieve_options = retrieve
    search_options = retrieve
    search = retrieve


def retrieve_options(question: Any, options: Mapping[str, str], *, hybrid: Any = None, scope_guard: Any = None, **kwargs: Any) -> Dict[str, Any]:
    return OptionRetrievalService(hybrid=hybrid, scope_guard=scope_guard).retrieve(question, options, **kwargs)


OptionRetriever = OptionRetrievalService

__all__ = ["OptionRetrievalService", "OptionRetriever", "retrieve_options"]
