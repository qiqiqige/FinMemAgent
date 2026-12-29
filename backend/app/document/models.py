from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class BoundingBox(BaseModel):
    """Page coordinates in PDF points, when the parser can provide them."""

    x0: float = 0.0
    y0: float = 0.0
    x1: float = 0.0
    y1: float = 0.0


class DocumentManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_id: str
    filename: str
    content_hash: str
    media_type: str
    title: str = ""
    domain: Optional[str] = None
    version: Optional[str] = None
    page_count: int = Field(default=0, ge=0)
    source_path: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DocumentPage(BaseModel):
    doc_id: str
    page: int = Field(ge=1)
    text: str = ""
    section: str = ""
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    tables: list[str] = Field(default_factory=list)
    coordinates: list[BoundingBox] = Field(default_factory=list)


class TableCell(BaseModel):
    row: int = Field(ge=0)
    column: int = Field(ge=0)
    value: str = ""
    unit: Optional[str] = None
    header: bool = False
    bbox: Optional[BoundingBox] = None


class TableBlock(BaseModel):
    table_id: str
    doc_id: str
    start_page: int = Field(ge=1)
    end_page: int = Field(ge=1)
    title: str = ""
    unit: Optional[str] = None
    headers: list[str] = Field(default_factory=list)
    cells: list[TableCell] = Field(default_factory=list)
    continued_from: Optional[str] = None
    continuation_of: Optional[str] = None

    def to_text(self) -> str:
        rows: dict[int, list[TableCell]] = {}
        for cell in self.cells:
            rows.setdefault(cell.row, []).append(cell)
        lines = [self.title] if self.title else []
        if self.unit:
            lines.append(f"单位: {self.unit}")
        for row_number in sorted(rows):
            values = sorted(rows[row_number], key=lambda item: item.column)
            lines.append(" | ".join(cell.value for cell in values))
        return "\n".join(line for line in lines if line)


class DocumentChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    doc_id: str
    page: int = Field(ge=1)
    text: str
    kind: Literal["parent", "child", "table", "formula", "metadata"] = "child"
    parent_id: Optional[str] = None
    table_id: Optional[str] = None
    section: str = ""
    token_count: int = Field(default=0, ge=0)
    fact_ids: list[str] = Field(default_factory=list)
    support_score: float = Field(default=0.0, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ParseResult(BaseModel):
    manifest: DocumentManifest
    pages: list[DocumentPage] = Field(default_factory=list)
    tables: list[TableBlock] = Field(default_factory=list)
    chunks: list[DocumentChunk] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
