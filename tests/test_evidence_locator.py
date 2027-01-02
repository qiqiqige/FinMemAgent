from backend.app.document.evidence_locator import EvidenceLocatorService
from backend.app.document.models import (
    BoundingBox,
    DocumentChunk,
    DocumentManifest,
    DocumentPage,
    ParseResult,
    TableBlock,
    TableCell,
)
from backend.app.document.store import DocumentStore


def _result(doc_id: str, evidence_id: str = "ev-1") -> ParseResult:
    table = TableBlock(
        table_id="tbl-1",
        doc_id=doc_id,
        start_page=2,
        end_page=2,
        title="收入",
        unit="百万元",
        headers=["年度", "收入"],
        cells=[
            TableCell(row=0, column=0, value="2025", header=True),
            TableCell(row=0, column=1, value="120", bbox=BoundingBox(x0=10, y0=20, x1=30, y1=40)),
        ],
    )
    return ParseResult(
        manifest=DocumentManifest(doc_id=doc_id, filename=f"{doc_id}.md", content_hash="hash", media_type="text/markdown", page_count=2),
        pages=[DocumentPage(doc_id=doc_id, page=2, text="收入表")],
        tables=[table],
        chunks=[
            DocumentChunk(
                evidence_id=evidence_id,
                doc_id=doc_id,
                page=2,
                text="2025 | 120",
                kind="table",
                table_id="tbl-1",
                metadata={"row": 0, "column": 1},
            )
        ],
    )


def test_locator_returns_page_table_cell_and_bbox(tmp_path):
    store = DocumentStore(tmp_path / "documents")
    store.put(_result("doc-a"))
    located = EvidenceLocatorService(store).lookup("doc-a", "ev-1")
    assert located is not None
    assert located.locator.evidence_id == "ev-1"
    assert located.locator.doc_id == "doc-a"
    assert located.locator.row == 0
    assert located.locator.column == 1
    assert located.locator.bbox is not None
    assert located.page is not None and located.page.page == 2
    assert located.table is not None and located.table.table_id == "tbl-1"


def test_locator_is_document_scoped_and_unknown_ids_return_none(tmp_path):
    store = DocumentStore(tmp_path / "documents")
    store.put(_result("doc-a", "shared-id"))
    store.put(_result("doc-b", "other-id"))
    service = EvidenceLocatorService(store)
    assert service.lookup("doc-b", "shared-id") is None
    assert service.lookup("doc-a", "missing") is None
    assert service.lookup("missing-doc", "shared-id") is None


def test_api_locator_returns_404_for_unknown_evidence(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    import backend.app.main as main

    store = DocumentStore(tmp_path / "documents")
    store.put(_result("doc-api"))
    monkeypatch.setattr(main, "_evidence_locator", EvidenceLocatorService(store))
    client = TestClient(main.app)
    response = client.get("/v1/documents/doc-api/evidence/ev-1")
    assert response.status_code == 200
    payload = response.json()
    assert payload["locator"]["page"] == 2
    assert payload["locator"]["row"] == 0
    assert client.get("/v1/documents/doc-api/evidence/missing").status_code == 404
