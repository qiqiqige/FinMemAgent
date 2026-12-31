"""Coordinate-aware table reconstruction primitives.

The module accepts plain mappings so it can be used by any page extractor without
coupling the document service to one PDF or OCR provider. Inputs keep their
coordinates and provenance all the way to the reconstructed table payload.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

_NUMBER_RE = re.compile(r"[-+]?\d[\d,，]*(?:\.\d+)?(?:%|％|元|万元|亿元|万|亿|倍|pp)?")
_YEAR_RE = re.compile(r"(?:19|20)\d{2}\s*(?:年|年度)?")
_UNIT_RE = re.compile(r"(?:单位|金额单位|币种)\s*(?:为|是)?\s*[:：]?\s*((?:人民币)?(?:百万元|千元|万元|亿元|港元|美元|元|%|％))")


def _clean_text(value: Any) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text)


def _bbox(value: Any) -> tuple[float, float, float, float] | None:
    if value is None:
        return None
    if isinstance(value, Mapping):
        values = [value.get(key, 0.0) for key in ("x0", "y0", "x1", "y1")]
    else:
        try:
            values = list(value)
        except TypeError:
            return None
    if len(values) < 4:
        return None
    try:
        x0, y0, x1, y1 = (float(item) for item in values[:4])
    except (TypeError, ValueError):
        return None
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _stable_id(*parts: Any) -> str:
    encoded = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(encoded.encode("utf-8", errors="ignore")).hexdigest()[:20]


def stable_table_id(doc_id: str, page: int, index: int = 0, *, caption: str = "", header: Sequence[str] | None = None, bbox: Any = None) -> str:
    normalized_header = [_clean_text(value) for value in (header or [])]
    return f"tbl_{_stable_id(doc_id, int(page), int(index), _clean_text(caption), normalized_header, _bbox(bbox))}"


@dataclass
class ReconstructedCell:
    row: int
    column: int
    value: str
    bbox: tuple[float, float, float, float] | None = None
    header: bool = False
    source: str = "text_grid"
    confidence: float | None = None
    row_id: str = ""
    column_key: str = ""
    is_continuation: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"row": self.row, "column": self.column, "value": self.value, "bbox": list(self.bbox) if self.bbox else None, "header": self.header, "source": self.source, "confidence": self.confidence, "row_id": self.row_id, "column_key": self.column_key, "is_continuation": self.is_continuation, "metadata": dict(self.metadata)}


@dataclass
class ReconstructedTable:
    doc_id: str
    table_id: str
    start_page: int
    end_page: int
    page_spans: list[dict[str, Any]]
    rows: list[list[str]]
    cells: list[ReconstructedCell]
    header_rows: list[list[str]]
    column_keys: list[str]
    title: str = ""
    unit: str = ""
    currency: str = ""
    periods: list[str] = field(default_factory=list)
    reconstruction_method: str = "text_grid"
    quality_flags: list[str] = field(default_factory=list)
    source_table_ids: list[str] = field(default_factory=list)
    continuation_of: str | None = None
    continuation_reason: list[str] = field(default_factory=list)
    confidence: float | None = None

    @property
    def bbox(self) -> tuple[float, float, float, float] | None:
        boxes = [cell.bbox for cell in self.cells if cell.bbox]
        if not boxes:
            return None
        return (min(box[0] for box in boxes), min(box[1] for box in boxes), max(box[2] for box in boxes), max(box[3] for box in boxes))

    @property
    def headers(self) -> list[str]:
        return list(self.column_keys)

    def to_dict(self) -> dict[str, Any]:
        return {"doc_id": self.doc_id, "table_id": self.table_id, "start_page": self.start_page, "end_page": self.end_page, "page_spans": [dict(span) for span in self.page_spans], "rows": [list(row) for row in self.rows], "cells": [cell.to_dict() for cell in self.cells], "header_rows": [list(row) for row in self.header_rows], "column_keys": list(self.column_keys), "headers": list(self.column_keys), "title": self.title, "unit": self.unit, "currency": self.currency, "periods": list(self.periods), "reconstruction_method": self.reconstruction_method, "quality_flags": list(self.quality_flags), "source_table_ids": list(self.source_table_ids), "continuation_of": self.continuation_of, "continuation_reason": list(self.continuation_reason), "confidence": self.confidence, "bbox": list(self.bbox) if self.bbox else None}


def _coerce_span(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return {"text": _clean_text(value.get("text", value.get("value", ""))), "bbox": _bbox(value.get("bbox")), "source": str(value.get("source", "embedded_text")), "confidence": value.get("confidence"), "bold": bool(value.get("bold", False))}
    return {"text": _clean_text(value), "bbox": None, "source": "text_grid", "confidence": None, "bold": False}


def _group_spans_into_rows(spans: Iterable[Any], y_tolerance: float = 4.0) -> list[list[dict[str, Any]]]:
    normalized = [_coerce_span(item) for item in spans]
    normalized = [item for item in normalized if item["text"]]
    normalized.sort(key=lambda item: ((item["bbox"] or (0.0, 0.0, 0.0, 0.0))[1], (item["bbox"] or (0.0, 0.0, 0.0, 0.0))[0]))
    groups: list[list[dict[str, Any]]] = []
    y_centers: list[float] = []
    for item in normalized:
        box = item["bbox"]
        center = (box[1] + box[3]) / 2 if box else (y_centers[-1] if y_centers else 0.0)
        target = next((index for index, y_center in enumerate(y_centers) if abs(center - y_center) <= y_tolerance), None)
        if target is None:
            groups.append([item]); y_centers.append(center)
        else:
            groups[target].append(item)
            y_centers[target] = sum(((entry["bbox"][1] + entry["bbox"][3]) / 2 if entry["bbox"] else center) for entry in groups[target]) / len(groups[target])
    for group in groups:
        group.sort(key=lambda item: (item["bbox"] or (0.0, 0.0, 0.0, 0.0))[0])
    return groups


def _expand_header_rows(header_rows: list[list[str]], width: int) -> list[str]:
    if not header_rows or width <= 0:
        return [f"column_{index + 1}" for index in range(width)]
    expanded: list[list[str]] = []
    for row_index, row in enumerate(header_rows):
        values = [_clean_text(value) for value in row[:width]] + [""] * max(0, width - len(row))
        values = values[:width]
        for column in range(width):
            if not values[column] and column:
                values[column] = values[column - 1]
            if not values[column] and row_index and column < len(expanded[-1]):
                values[column] = expanded[-1][column]
        expanded.append(values)
    keys: list[str] = []
    for column in range(width):
        parts: list[str] = []
        for row in expanded:
            value = row[column]
            if value and value not in parts:
                parts.append(value)
        keys.append("-".join(parts) if parts else f"column_{column + 1}")
    return keys


def _infer_header_rows(rows: list[list[str]], explicit: Sequence[Sequence[str]] | None = None) -> list[list[str]]:
    if explicit:
        return [[_clean_text(value) for value in row] for row in explicit if row]
    headers: list[list[str]] = []
    for row in rows[:4]:
        values = [_clean_text(value) for value in row]
        nonempty = [value for value in values if value]
        has_year = any(_YEAR_RE.search(value) for value in nonempty)
        numeric_count = sum(bool(_NUMBER_RE.fullmatch(value.replace(" ", ""))) for value in nonempty)
        if not nonempty:
            continue
        if has_year or numeric_count == 0:
            headers.append(values)
        else:
            break
    return headers[:3]


def _infer_unit(title: str, rows: Sequence[Sequence[str]], explicit: str | None) -> str:
    if explicit:
        return _clean_text(explicit)
    haystack = " ".join([title] + [" ".join(row) for row in rows[:2]])
    match = _UNIT_RE.search(haystack)
    return match.group(1) if match else ""


def _infer_periods(header_rows: Sequence[Sequence[str]]) -> list[str]:
    periods: list[str] = []
    for row in header_rows:
        for value in row:
            for match in _YEAR_RE.findall(value):
                normalized = re.sub(r"\s+", "", match)
                if normalized not in periods:
                    periods.append(normalized)
    return periods


def _rows_from_input(rows: Any, spans: Any, y_tolerance: float) -> tuple[list[list[str]], list[list[dict[str, Any]]], str]:
    if spans is not None:
        grouped = _group_spans_into_rows(spans, y_tolerance=y_tolerance)
        return [[item["text"] for item in group] for group in grouped], grouped, "coordinate_text"
    if rows is None:
        return [], [], "text_grid"
    output_rows: list[list[str]] = []
    metadata_rows: list[list[dict[str, Any]]] = []
    for row in rows:
        row_values: list[str] = []
        row_meta: list[dict[str, Any]] = []
        for cell in row:
            if isinstance(cell, Mapping):
                value = _clean_text(cell.get("value", cell.get("text", "")))
                row_meta.append(_coerce_span(cell))
            else:
                value = _clean_text(cell)
                row_meta.append(_coerce_span(cell))
            row_values.append(value)
        output_rows.append(row_values); metadata_rows.append(row_meta)
    return output_rows, metadata_rows, "text_grid"


def reconstruct_table(*, doc_id: str = "unknown", page: int = 1, rows: Sequence[Sequence[Any]] | None = None, grid: Sequence[Sequence[Any]] | None = None, spans: Sequence[Any] | None = None, bbox: Any = None, caption: str = "", title: str | None = None, table_id: str | None = None, unit: str | None = None, currency: str = "", header_rows: Sequence[Sequence[Any]] | None = None, table_index: int = 0, source: str | None = None, confidence: float | None = None, y_tolerance: float = 4.0) -> ReconstructedTable:
    if rows is None and grid is not None:
        rows = grid
    if title and not caption:
        caption = title
    normalized_rows, metadata_rows, method = _rows_from_input(rows, spans, y_tolerance)
    width = max((len(row) for row in normalized_rows), default=0)
    original_widths = [len(row) for row in normalized_rows]
    normalized_rows = [row + [""] * (width - len(row)) for row in normalized_rows]
    explicit_headers = [[_clean_text(value) for value in row] for row in header_rows] if header_rows is not None else None
    inferred_headers = _infer_header_rows(normalized_rows, explicit_headers)
    keys = _expand_header_rows(inferred_headers, width)
    resolved_unit = _infer_unit(_clean_text(caption), normalized_rows, unit)
    periods = _infer_periods(inferred_headers)
    resolved_table_id = table_id or stable_table_id(doc_id, page, table_index, caption=caption, header=keys, bbox=bbox)
    header_count = len(inferred_headers)
    quality_flags: list[str] = []
    if not normalized_rows: quality_flags.append("empty_table")
    if width < 2: quality_flags.append("insufficient_columns")
    if header_count == 0 and normalized_rows: quality_flags.append("header_missing")
    if any(row_width != width for row_width in original_widths): quality_flags.append("column_count_mismatch")
    cells: list[ReconstructedCell] = []
    for row_index, row in enumerate(normalized_rows):
        row_meta = metadata_rows[row_index] if row_index < len(metadata_rows) else []
        for column, value in enumerate(row):
            meta = row_meta[column] if column < len(row_meta) else {}
            cells.append(ReconstructedCell(row=row_index, column=column, value=value, bbox=meta.get("bbox"), header=row_index < header_count, source=str(source or meta.get("source") or method), confidence=confidence if confidence is not None else meta.get("confidence"), row_id=f"{resolved_table_id}:r{row_index}", column_key=keys[column] if column < len(keys) else f"column_{column + 1}"))
    span_bbox = _bbox(bbox)
    page_span = {"page": int(page), "bbox": list(span_bbox) if span_bbox else None, "source_table_id": resolved_table_id}
    return ReconstructedTable(doc_id=str(doc_id), table_id=resolved_table_id, start_page=int(page), end_page=int(page), page_spans=[page_span], rows=normalized_rows, cells=cells, header_rows=inferred_headers, column_keys=keys, title=_clean_text(caption), unit=resolved_unit, currency=_clean_text(currency), periods=periods, reconstruction_method=source or method, quality_flags=quality_flags, source_table_ids=[resolved_table_id], confidence=confidence)


def reconstruct_from_spans(**kwargs: Any) -> ReconstructedTable:
    return reconstruct_table(**kwargs)


def reconstruct_from_grid(**kwargs: Any) -> ReconstructedTable:
    return reconstruct_table(**kwargs)


def reconstruct_tables(candidates: Iterable[Mapping[str, Any] | ReconstructedTable]) -> list[ReconstructedTable]:
    output: list[ReconstructedTable] = []
    for candidate in candidates:
        if isinstance(candidate, ReconstructedTable): output.append(candidate)
        else: output.append(reconstruct_table(**dict(candidate)))
    return output


def as_table_block_payload(table: ReconstructedTable) -> dict[str, Any]:
    payload = table.to_dict()
    payload["continued_from"] = table.continuation_of
    return payload

