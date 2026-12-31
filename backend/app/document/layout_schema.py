"""Stable contracts for coordinate-aware document layout extraction."""
from __future__ import annotations

from enum import Enum
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LayoutParseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parser_version: str = "layout-v1"
    enable_ocr: bool = False
    ocr_language: str = "chi_sim+eng"
    ocr_dpi: int = Field(default=150, ge=72, le=400)
    min_ocr_confidence: float = Field(default=0.65, ge=0.0, le=1.0)
    max_pages: int = Field(default=200, ge=1)
    max_table_cells: int = Field(default=10000, ge=1)
    merge_gap_pages: int = Field(default=1, ge=0)


class LayoutBBox(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x0: float
    y0: float
    x1: float
    y1: float

    @field_validator("x1")
    @classmethod
    def x1_not_before_x0(cls, value: float, info):
        if "x0" in info.data and value < info.data["x0"]:
            raise ValueError("x1 must be >= x0")
        return value

    @field_validator("y1")
    @classmethod
    def y1_not_before_y0(cls, value: float, info):
        if "y0" in info.data and value < info.data["y0"]:
            raise ValueError("y1 must be >= y0")
        return value

    def as_list(self) -> list[float]:
        return [self.x0, self.y0, self.x1, self.y1]


class LayoutBlock(BaseModel):
    model_config = ConfigDict(extra="allow")

    block_id: str
    kind: str = "text"
    text: str = ""
    bbox: Optional[List[float]] = None
    source: str = "embedded_text"
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("bbox")
    @classmethod
    def normalize_bbox(cls, value: Optional[List[float]]) -> Optional[List[float]]:
        if value is None:
            return None
        if len(value) != 4:
            raise ValueError("bbox must contain four coordinates")
        numbers = [float(item) for item in value]
        x0, y0, x1, y1 = numbers
        if x1 < x0 or y1 < y0:
            raise ValueError("bbox coordinates must be ordered")
        return numbers


class LayoutPage(BaseModel):
    model_config = ConfigDict(extra="allow")

    page: int = Field(ge=1)
    page_id: str
    width: float = Field(ge=0.0)
    height: float = Field(ge=0.0)
    rotation: int = 0
    text: str = ""
    text_source: Literal["embedded_text", "ocr", "mixed", "empty"] = "empty"
    ocr_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    blocks: list[LayoutBlock] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    tables: list[dict[str, Any]] = Field(default_factory=list)


class TableSpanRef(BaseModel):
    model_config = ConfigDict(extra="allow")

    page: int = Field(ge=1)
    bbox: Optional[List[float]] = None
    source_table_id: str = ""
    page_height: Optional[float] = None


class OCRWord(BaseModel):
    model_config = ConfigDict(extra="allow")

    text: str
    bbox: Optional[List[float]] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class OCRPageResult(BaseModel):
    model_config = ConfigDict(extra="allow")

    text: str = ""
    blocks: list[LayoutBlock] = Field(default_factory=list)
    words: list[OCRWord] = Field(default_factory=list)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    engine: str = "unknown"
    version: str = "unknown"


class LayoutDocument(BaseModel):
    model_config = ConfigDict(extra="allow")

    doc_id: str
    filename: str
    content_hash: str
    parser_version: str = "layout-v1"
    pages: list[LayoutPage] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    page_count: int = 0


class DocumentParseError(RuntimeError):
    """Raised when the input cannot produce a document object at all."""
