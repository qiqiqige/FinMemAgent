from __future__ import annotations

from backend.app.document.models import DocumentChunk
from backend.app.retrieval.hybrid_contracts import RetrievalQuery
from backend.app.retrieval.hybrid_service import ChannelHit, HybridRetrievalService, rrf_fuse
from backend.app.retrieval.index import LexicalIndex
from backend.app.retrieval.structured_channel import StructuredChannel


def _chunks():
    return [
        DocumentChunk(
            evidence_id="d1:e1",
            doc_id="d1",
            page=1,
            text="甲公司 2025年 营业收入 120 亿元",
            kind="table",
            table_id="t1",
            metadata={"company_name": "甲公司", "fiscal_year": 2025, "product_name": "核心业务", "unit": "亿元"},
            fact_ids=["fact-revenue-d1"],
        ),
        DocumentChunk(
            evidence_id="d2:e1",
            doc_id="d2",
            page=2,
            text="乙公司 2025年 营业收入 90 亿元",
            kind="table",
            table_id="t2",
            metadata={"company_name": "乙公司", "fiscal_year": 2025, "product_name": "核心业务", "unit": "亿元"},
            fact_ids=["fact-revenue-d2"],
        ),
        DocumentChunk(
            evidence_id="d1:e2",
            doc_id="d1",
            page=3,
            text="甲公司 2024年 净利润 15 亿元",
            kind="child",
            parent_id="d1:p1",
            metadata={"company_name": "甲公司", "fiscal_year": 2024, "unit": "亿元"},
            fact_ids=["fact-profit-d1"],
        ),
    ]


def _vector_hits(query: str, *, top_k: int = 8, **kwargs):
    return [
        {"evidence_id": "d2:e1", "doc_id": "d2", "page": 2, "text": "乙公司 2025年 营业收入 90 亿元", "score": 0.95, "fact_ids": ["fact-revenue-d2"]},
        {"evidence_id": "d1:e1", "doc_id": "d1", "page": 1, "text": "甲公司 2025年 营业收入 120 亿元", "score": 0.90, "fact_ids": ["fact-revenue-d1"]},
    ][:top_k]


def _structured_adapter(chunks):
    channel = StructuredChannel(chunks)

    def search(*, query, filters=None, top_k=8, doc_ids=None, table_only=False):
        request = RetrievalQuery(raw_query=query, filters=filters or {}, doc_ids=list(doc_ids or ()), top_k=top_k, table_only=table_only)
        return channel.search(request, top_k=top_k)

    return search


def test_retrieval_query_aliases_and_structured_filtering():
    query = RetrievalQuery(raw_query="营业收入", filters={"company": "甲公司", "year": 2025})
    assert query.filters == {"company_name": "甲公司", "fiscal_year": 2025}
    hits = StructuredChannel(_chunks()).search(query)
    assert [hit.evidence_id for hit in hits] == ["d1:e1"]
    assert hits[0].metadata["company_name"] == "甲公司"
    assert hits[0].citation["locator"] == "d1:e1"


def test_rrf_fuse_deduplicates_and_keeps_channel_scores():
    fused = rrf_fuse(
        {
            "bm25": [ChannelHit("d1:e1", doc_id="d1", raw_score=4.0, text="营业收入")],
            "vector": [ChannelHit("d1:e1", doc_id="d1", raw_score=0.9, text="营业收入")],
        },
        top_k=4,
    )
    assert len(fused) == 1
    assert set(fused[0].channel_scores) == {"bm25", "vector"}
    assert fused[0].evidence_id == "d1:e1"


def test_hybrid_service_fuses_channels_and_limits_document_repetition():
    chunks = _chunks()
    lexical = LexicalIndex()
    lexical.add(chunks)
    service = HybridRetrievalService(
        lexical=lexical,
        vector=_vector_hits,
        structured=_structured_adapter(chunks),
        max_per_doc=1,
    )
    result = service.search("营业收入 2025年", top_k=2, per_channel_k=4)
    assert len(result) == 2
    assert {item["doc_id"] for item in result} == {"d1", "d2"}
    assert all(item["citation"]["locator"] == item["evidence_id"] for item in result)
    assert {"bm25", "vector"}.intersection(result[0]["channels"])
    assert service.last_trace["selected_count"] == 2
    assert service.last_trace["document_coverage"] == 2


def test_vector_failure_falls_back_to_lexical_and_records_trace():
    lexical = LexicalIndex()
    lexical.add(_chunks())

    def failing_vector(*args, **kwargs):
        raise TimeoutError("vector timeout")

    service = HybridRetrievalService(lexical=lexical, vector=failing_vector)
    result = service.search("营业收入", top_k=2)
    assert result
    assert "vector_unavailable" in service.last_trace["fallbacks"]
    assert all("vector" not in item["channels"] for item in result)
    assert service.last_trace["channels"]["vector"]["status"] == "error"


def test_option_search_preserves_option_keys():
    lexical = LexicalIndex()
    lexical.add(_chunks())
    service = HybridRetrievalService(lexical=lexical, vector=_vector_hits)
    result = service.search_options(
        "哪家公司营业收入更高",
        {"A": "甲公司 120 亿元", "B": "乙公司 90 亿元"},
        top_k_each=2,
    )
    assert result
    assert any(item.get("option_keys") for item in result)
    assert all(item["citation"]["locator"] == item["evidence_id"] for item in result)


def test_table_only_and_doc_filter_are_applied_to_lexical_channel():
    lexical = LexicalIndex()
    lexical.add(_chunks())
    service = HybridRetrievalService(lexical=lexical)
    result = service.search("营业收入", doc_ids=["d1"], filters={"table_only": True}, top_k=5)
    assert result
    assert all(item["doc_id"] == "d1" for item in result)
    assert all(item["table_id"] == "t1" for item in result)
