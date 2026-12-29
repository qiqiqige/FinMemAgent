from pathlib import Path

from backend.app.document import DocumentParser, DocumentStore


def test_parser_preserves_pages_tables_and_parent_child_chunks(tmp_path: Path):
    raw = "财务概览\n单位：亿元\n指标 | 2024 | 2025\n营业收入 | 100 | 120\n\f第二页\n现金流同比增长 20%".encode("utf-8")
    result = DocumentParser(parent_chars=100, child_chars=20).parse_bytes(raw, filename="report.txt", doc_id="report-1")
    assert result.manifest.content_hash
    assert result.manifest.page_count == 2
    assert result.tables
    assert result.tables[0].headers == ["指标", "2024", "2025"]
    assert any(chunk.kind == "parent" for chunk in result.chunks)
    assert any(chunk.kind == "child" and chunk.parent_id for chunk in result.chunks)

    store = DocumentStore(tmp_path / "documents")
    store.put(result)
    loaded = store.get("report-1")
    assert loaded is not None
    assert loaded.manifest.content_hash == result.manifest.content_hash
    assert [item.doc_id for item in store.manifests()] == ["report-1"]
