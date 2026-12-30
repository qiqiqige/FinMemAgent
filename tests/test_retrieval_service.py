from backend.app.document import DocumentParser
from backend.app.retrieval import RetrievalService


def test_retrieval_supports_filters_options_and_parent_backfill():
    result = DocumentParser(parent_chars=200, child_chars=30).parse_bytes(
        "比亚迪 2024 年营业收入 100 亿元，研发投入 10 亿元。\n现金流量净额 20 亿元。".encode("utf-8"),
        filename="byd.txt",
        doc_id="byd-2024",
    )
    service = RetrievalService()
    service.add_result(result)
    hits = service.search("研发投入", doc_ids=["byd-2024"], top_k=3, include_parents=True)
    assert hits
    assert all(item["doc_id"] == "byd-2024" for item in hits)
    assert any(item["parent_id"] is not None for item in hits)

    option_hits = service.search_options(
        "公司经营表现",
        {"A": "营业收入增长", "B": "现金流量净额"},
        doc_ids=["byd-2024"],
        top_k_each=1,
    )
    assert option_hits
    assert all(item["metadata"].get("option_key") in {"A", "B"} for item in option_hits)
