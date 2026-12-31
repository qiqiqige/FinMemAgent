from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
FIXTURE = ROOT / "data" / "smoke_input.json"
RESULT = ROOT / "results" / "smoke-report.json"


def _valid_locator(item):
    citation = item.get("citation") or {}
    return bool(item.get("evidence_id")) and citation.get("locator") == item.get("evidence_id") and citation.get("page") is not None


def _build_service(chunks):
    from backend.app.retrieval.hybrid_service import HybridRetrievalService
    from backend.app.retrieval.index import LexicalIndex
    from backend.app.retrieval.structured_channel import StructuredChannel
    from backend.app.retrieval.hybrid_contracts import RetrievalQuery

    lexical = LexicalIndex()
    lexical.add(chunks)
    vector_hits = [
        {"evidence_id": "d2:e1", "doc_id": "d2", "page": 2, "text": "乙公司 2025年 营业收入 90 亿元", "score": 0.95},
        {"evidence_id": "d1:e1", "doc_id": "d1", "page": 1, "text": "甲公司 2025年 营业收入 120 亿元", "score": 0.90},
    ]

    def vector(query, top_k=8, **kwargs):
        return vector_hits[:top_k]

    structured_channel = StructuredChannel(chunks)

    def structured(*, query, filters=None, top_k=8, doc_ids=None, table_only=False):
        request = RetrievalQuery(raw_query=query, filters=filters or {}, doc_ids=list(doc_ids or ()), top_k=top_k, table_only=table_only)
        return structured_channel.search(request, top_k=top_k)

    return HybridRetrievalService(lexical=lexical, vector=vector, structured=structured)


def main():
    from backend.app.document.models import DocumentChunk
    from backend.app.retrieval.hybrid_contracts import RetrievalQuery
    from backend.app.retrieval.structured_channel import StructuredChannel

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    chunks = [DocumentChunk(**item) for item in fixture["chunks"]]
    service = _build_service(chunks)
    latencies = []
    hits = []
    for _ in range(20):
        started = time.perf_counter()
        hits = service.search("营业收入 2025年", top_k=4, per_channel_k=8)
        latencies.append((time.perf_counter() - started) * 1000)
    channels = {channel: data for channel, data in service.last_trace.get("channels", {}).items()}
    channel_hits = sum(int(data.get("hit_count", 0)) for data in channels.values())
    unique_ids = {item.get("evidence_id") for item in hits}
    overlap = 0
    if len(channels) >= 2:
        sets = []
        for data in channels.values():
            sets.append(set(data.get("evidence_ids", [])))
        overlap = len(set.intersection(*sets)) if sets else 0
    structured_hits = StructuredChannel(chunks).search(
        RetrievalQuery(raw_query="营业收入", filters={"company": "甲公司", "year": 2025}),
        top_k=8,
    )
    structured_precision = (
        sum(hit.metadata.get("company_name") == "甲公司" for hit in structured_hits) / len(structured_hits)
        if structured_hits
        else 0.0
    )
    option_hits = service.search_options(
        "哪家公司营业收入更高",
        {"A": "甲公司 120 亿元", "B": "乙公司 90 亿元"},
        top_k_each=2,
    )

    def failing_vector(*args, **kwargs):
        raise TimeoutError("vector timeout")

    fallback_service = _build_service(chunks)
    fallback_service.vector = failing_vector
    fallback_service.search("营业收入", top_k=2)
    report = {
        "dataset_version": fixture.get("dataset_version"),
        "source": fixture.get("source"),
        "metrics": {
            "channel_hit_rate": round(sum(bool(data.get("hit_count")) for data in channels.values()) / 3, 4),
            "evidence_dedup_rate": round(1 - len(unique_ids) / max(1, channel_hits), 4),
            "cross_channel_overlap": overlap,
            "structured_filter_precision_smoke": round(structured_precision, 4),
            "document_coverage_at_k": len({item.get("doc_id") for item in hits if item.get("doc_id")}),
            "option_coverage_at_k": round(
                len({option for item in option_hits for option in item.get("option_keys", [])}) / 2,
                4,
            ),
            "citation_locator_valid_rate": round(sum(_valid_locator(item) for item in hits) / max(1, len(hits)), 4),
            "vector_fallback_rate": 1.0 if "vector_unavailable" in fallback_service.last_trace.get("fallbacks", []) else 0.0,
            "p95_retrieval_latency_ms": round(sorted(latencies)[max(0, math.ceil(len(latencies) * 0.95) - 1)], 3),
            "latency_sample_count": len(latencies),
        },
        "trace": service.last_trace,
        "hits": hits,
        "accuracy": None,
        "qps": None,
        "gpu_deployment": None,
        "notes": ["Synthetic hybrid retrieval smoke only", "No answer accuracy, production QPS, or GPU deployment result is inferred"],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
