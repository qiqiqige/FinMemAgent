"""Document-scoped evidence lookup for citation navigation."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from backend.app.document.models import BoundingBox, DocumentChunk, DocumentPage, TableBlock
from backend.app.document.store import DocumentStore


class EvidenceLocator(BaseModel):
    """Stable locator that a client can copy or use for page navigation."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    doc_id: str
    page: int = Field(ge=1)
    table_id: Optional[str] = None
    row: Optional[int] = Field(default=None, ge=0)
    column: Optional[int] = Field(default=None, ge=0)
    bbox: Optional[BoundingBox] = None
    quote: str = ""
    source_kind: str = "child"


class EvidenceLookup(BaseModel):
    """Evidence payload used by the citation drawer."""

    model_config = ConfigDict(extra="forbid")

    locator: EvidenceLocator
    chunk: DocumentChunk
    page: Optional[DocumentPage] = None
    table: Optional[TableBlock] = None


def _metadata_cell(metadata: dict[str, Any]) -> dict[str, Any]:
    value = metadata.get("cell")
    return value if isinstance(value, dict) else {}


def _optional_int(metadata: dict[str, Any], *keys: str) -> Optional[int]:
    cell = _metadata_cell(metadata)
    for key in (*keys,):
        value = metadata.get(key, cell.get(key))
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    return None


def _bbox(metadata: dict[str, Any]) -> Optional[BoundingBox]:
    raw = metadata.get("bbox")
    if raw is None:
        raw = _metadata_cell(metadata).get("bbox")
    if isinstance(raw, BoundingBox):
        return raw
    if isinstance(raw, dict):
        try:
            return BoundingBox.model_validate(raw)
        except Exception:
            return None
    return None


class EvidenceLocatorService:
    """Resolve an evidence id inside one document boundary."""

    def __init__(self, store: DocumentStore) -> None:
        self.store = store

    def lookup(self, doc_id: str, evidence_id: str) -> Optional[EvidenceLookup]:
        document = self.store.get(str(doc_id))
        if document is None:
            return None
        chunk = next((item for item in document.chunks if item.evidence_id == str(evidence_id)), None)
        if chunk is None or chunk.doc_id != str(doc_id):
            return None
        table = None
        if chunk.table_id:
            table = next(
                (item for item in document.tables if item.table_id == chunk.table_id and item.doc_id == str(doc_id)),
                None,
            )
        page = next((item for item in document.pages if item.page == chunk.page), None)
        metadata = dict(chunk.metadata or {})
        row = _optional_int(metadata, "row", "row_index")
        column = _optional_int(metadata, "column", "column_index")
        cell_bbox = _bbox(metadata)
        if table is not None and (row is not None or column is not None):
            cell = next(
                (item for item in table.cells if item.row == row and item.column == column),
                None,
            )
            if cell is not None and cell_bbox is None:
                cell_bbox = cell.bbox
        locator = EvidenceLocator(
            evidence_id=chunk.evidence_id,
            doc_id=chunk.doc_id,
            page=chunk.page,
            table_id=chunk.table_id,
            row=row,
            column=column,
            bbox=cell_bbox,
            quote=chunk.text,
            source_kind=chunk.kind,
        )
        return EvidenceLookup(locator=locator, chunk=chunk, page=page, table=table)


__all__ = ["EvidenceLocator", "EvidenceLookup", "EvidenceLocatorService"]
