from __future__ import annotations

from typing import Literal, Optional, Union
from pydantic import BaseModel, Field


class SearchCorpusInput(BaseModel):
    query: str
    doc_ids: list[str] = Field(default_factory=list)
    top_k: int = Field(default=8, ge=1, le=50)
    mode: Literal["hybrid", "keyword", "dense", "table"] = "hybrid"


class ReadTableInput(BaseModel):
    doc_id: str
    table_id: str
    rows: Optional[list[int]] = None
    columns: Optional[list[str]] = None


class CalculateInput(BaseModel):
    expression: str
    variables: dict[str, float] = Field(default_factory=dict)
    unit: Optional[str] = None


class VerifyCitationInput(BaseModel):
    claim: str
    doc_id: str
    locator: str
    quote: str


class ToolCall(BaseModel):
    name: str
    arguments: dict
    call_id: str


class ToolResult(BaseModel):
    call_id: str
    name: str
    ok: bool
    output: Union[dict, str]
    error: Optional[str] = None
