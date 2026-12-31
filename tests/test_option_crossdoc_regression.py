from __future__ import annotations

from dataclasses import dataclass

from backend.app.retrieval.option_query_builder import build_option_queries
from backend.app.retrieval.option_retrieval_service import OptionRetrievalService
from backend.app.retrieval.scope_guard import ScopeGuard


@dataclass
class _Question:
    qid: str
    question: str
    options: dict[str, str]
    doc_ids: list[str]


class _FakeHybrid:
    def __init__(self, *, fail_vector: bool = False) -> None:
        self.calls: list[tuple[str, str]] = []
        self.fail_vector = fail_vector
        self.last_trace = {"fallbacks": ["vector_unavailable"] if fail_vector else []}

    def search(self, query: str, *, options=None, **kwargs):
        option_key = next(iter(options or {"A": ""}))
        self.calls.append((option_key, query))
        self.last_trace = {"fallbacks": ["vector_unavailable"] if self.fail_vector else []}
        if option_key == "C":
            return []
        shared = {
            "evidence_id": "shared:e1",
            "doc_id": "doc-shared",
            "page": 3,
            "text": "共同定义",
            "support_score": 0.7,
            "citation": {"page": 3},
        }
        specific = {
            "evidence_id": f"{option_key}:e1",
            "doc_id": "doc-a" if option_key == "A" else "doc-b",
            "page": 1 if option_key == "A" else 2,
            "text": "营业收入增长" if option_key == "A" else "净利润增长",
            "support_score": 0.9,
            "metadata": {"company_name": "甲公司", "fiscal_year": "2025"},
            "citation": {"page": 1 if option_key == "A" else 2},
        }
        return [specific, shared]


def _question() -> _Question:
    return _Question(
        qid="q-option",
        question="根据两份材料判断下列说法",
        options={"A": "营业收入增长", "B": "净利润增长", "C": "资产翻倍"},
        doc_ids=["doc-a", "doc-b"],
    )


def test_option_queries_are_independent_and_sorted():
    queries = build_option_queries(_question())
    assert list(queries) == ["A", "B", "C"]
    assert queries["A"].option_key == "A"
    assert all("净利润增长" not in variant for variant in queries["A"].query_variants)
    assert all("营业收入增长" not in variant for variant in queries["B"].query_variants)
    assert queries["A"].doc_ids == ["doc-a", "doc-b"]


def test_service_reports_missing_option_and_keeps_option_trace():
    hybrid = _FakeHybrid()
    report = OptionRetrievalService(hybrid=hybrid).retrieve(_question())
    assert report["covered_options"] == ["A", "B"]
    assert report["missing_options"] == ["C"]
    assert report["trace"]["A"]["option_key"] == "A"
    assert report["trace"]["C"]["hit_count"] == 0
    assert {key for key, _ in hybrid.calls} == {"A", "B", "C"}


def test_shared_evidence_is_merged_with_option_keys_and_valid_locator():
    report = OptionRetrievalService(hybrid=_FakeHybrid()).retrieve(_question())
    shared = next(item for item in report["evidence"] if item["evidence_id"] == "shared:e1")
    assert set(shared["option_keys"]) == {"A", "B"}
    assert shared["citation"]["locator"] == "shared:e1"
    assert report["metrics"]["option_evidence_overlap"] >= 1
    assert report["metrics"]["citation_locator_valid_rate"] == 1.0


def test_scope_guard_blocks_cross_company_evidence():
    class _LeakHybrid(_FakeHybrid):
        def search(self, query: str, *, options=None, **kwargs):
            return [
                {
                    "evidence_id": "wrong:e1",
                    "doc_id": "wrong",
                    "page": 9,
                    "text": "其他公司数据",
                    "metadata": {"company_name": "乙公司", "fiscal_year": "2025"},
                    "citation": {"page": 9},
                }
            ]

    scope_query = type("ScopeQuery", (), {"required": {"company_name": "甲公司", "fiscal_year": "2025"}, "allow_unknown": False, "clarification_required": False, "scope_key": ""})()
    report = OptionRetrievalService(hybrid=_LeakHybrid(), scope_guard=ScopeGuard()).retrieve(
        _question(), scope_queries={"A": scope_query, "B": scope_query, "C": scope_query}
    )
    assert report["evidence"] == []
    assert report["metrics"]["scope_leak_rate"] == 0.0
    assert report["missing_options"] == ["A", "B", "C"]


def test_vector_fallback_is_recorded_per_option_and_reported():
    report = OptionRetrievalService(hybrid=_FakeHybrid(fail_vector=True)).retrieve(_question())
    assert report["metrics"]["vector_fallback_rate"] == 1.0
    assert any("vector_unavailable" in item for item in report["fallbacks"])


def test_cross_document_coverage_and_latency_samples_are_reported():
    report = OptionRetrievalService(hybrid=_FakeHybrid()).retrieve(_question())
    assert report["metrics"]["cross_document_coverage_at_k"] >= 2
    assert report["metrics"]["p95_option_latency_ms"] is not None
    assert len(report["latency_samples"]) == 3
