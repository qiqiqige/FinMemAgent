"""Explainable cross-page table candidate matching and merging."""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Any, Iterable, Mapping, Sequence

from .table_reconstruction import ReconstructedCell, ReconstructedTable


def _value(table: Any, key: str, default: Any = None) -> Any:
    return table.get(key, default) if isinstance(table, Mapping) else getattr(table, key, default)


def _header(table: Any) -> list[str]:
    values = _value(table, "column_keys", None) or _value(table, "headers", None) or []
    return [str(value).strip() for value in values if str(value).strip()]


def _rows(table: Any) -> list[list[str]]:
    values = _value(table, "rows", None)
    if values is not None:
        return [[str(item or "") for item in row] for row in values]
    cells = _value(table, "cells", []) or []
    grouped: dict[int, list[Any]] = {}
    for cell in cells:
        grouped.setdefault(int(_value(cell, "row", 0)), []).append(cell)
    return [[str(_value(cell, "value", "") or "") for cell in sorted(grouped[index], key=lambda item: int(_value(item, "column", 0)))] for index in sorted(grouped)]


def _similarity(left: Sequence[str], right: Sequence[str]) -> float:
    left_set = {re.sub(r"\s+", "", value).casefold() for value in left if value}
    right_set = {re.sub(r"\s+", "", value).casefold() for value in right if value}
    return len(left_set & right_set) / max(1, len(left_set | right_set)) if left_set and right_set else 0.0


def _page_span(table: Any, page: int) -> Mapping[str, Any] | None:
    spans = _value(table, "page_spans", []) or []
    for span in spans:
        if int(span.get("page", page)) == page: return span
    return spans[-1] if spans else None


def _bbox(span: Mapping[str, Any] | None) -> tuple[float, float, float, float] | None:
    if not span or span.get("bbox") is None: return None
    value = span.get("bbox")
    values = [value.get(key, 0) for key in ("x0", "y0", "x1", "y1")] if isinstance(value, Mapping) else list(value)
    if len(values) < 4: return None
    try: return tuple(float(item) for item in values[:4])  # type: ignore[return-value]
    except (TypeError, ValueError): return None


def _is_near_page_boundary(table: Any, *, top: bool) -> bool:
    spans = _value(table, "page_spans", []) or []
    span = spans[-1] if spans else None
    box = _bbox(span)
    if not box: return False
    height = span.get("page_height") if span else None
    if height:
        return box[1] <= float(height) * 0.2 if top else box[3] >= float(height) * 0.8
    return box[1] <= 140 if top else box[3] >= 650


def score_continuation(previous: Any, current: Any, *, max_gap_pages: int = 1) -> tuple[float, list[str]]:
    prev_page = int(_value(previous, "end_page", _value(previous, "start_page", 0)))
    curr_page = int(_value(current, "start_page", 0))
    page_gap = curr_page - prev_page
    if page_gap <= 0 or page_gap > max_gap_pages + 1: return 0.0, ["page_gap_out_of_range"]
    reasons: list[str] = []; score = 0.0
    header_score = _similarity(_header(previous), _header(current))
    if header_score >= 0.5: score += 0.45; reasons.append(f"header_similarity={header_score:.2f}")
    elif header_score > 0: score += 0.2; reasons.append(f"weak_header_similarity={header_score:.2f}")
    prev_width = max((len(row) for row in _rows(previous)), default=0); curr_width = max((len(row) for row in _rows(current)), default=0)
    if prev_width and curr_width and abs(prev_width - curr_width) <= 1: score += 0.2; reasons.append(f"column_width={prev_width}:{curr_width}")
    prev_title = str(_value(previous, "title", "") or ""); curr_title = str(_value(current, "title", "") or "")
    if "续" in curr_title or "continued" in curr_title.casefold(): score += 0.25; reasons.append("explicit_continuation_caption")
    if prev_title and curr_title and _similarity([prev_title], [curr_title]) >= 0.5: score += 0.1; reasons.append("caption_match")
    prev_unit = str(_value(previous, "unit", "") or ""); curr_unit = str(_value(current, "unit", "") or "")
    if prev_unit and curr_unit and prev_unit == curr_unit: score += 0.08; reasons.append("unit_match")
    if _is_near_page_boundary(previous, top=False) and _is_near_page_boundary(current, top=True): score += 0.12; reasons.append("page_boundary_geometry")
    if page_gap > 1: score -= 0.08 * (page_gap - 1); reasons.append(f"gap_pages={page_gap}")
    return max(0.0, min(1.0, score)), reasons


def _cell_from_any(cell: Any, row_offset: int = 0) -> ReconstructedCell:
    if isinstance(cell, ReconstructedCell): return replace(cell, row=cell.row + row_offset, row_id="")
    if isinstance(cell, Mapping):
        return ReconstructedCell(row=int(cell.get("row", 0)) + row_offset, column=int(cell.get("column", 0)), value=str(cell.get("value", "") or ""), bbox=tuple(cell["bbox"]) if cell.get("bbox") else None, header=bool(cell.get("header", False)), source=str(cell.get("source", "text_grid")), confidence=cell.get("confidence"), row_id=str(cell.get("row_id", "")), column_key=str(cell.get("column_key", "")), is_continuation=bool(cell.get("is_continuation", False)), metadata=dict(cell.get("metadata", {})))
    return ReconstructedCell(row=row_offset, column=0, value=str(cell or ""))


def _merge_pair(previous: Any, current: Any, reasons: list[str], score: float) -> ReconstructedTable | dict[str, Any]:
    row_offset = len(_rows(previous))
    merged_rows = _rows(previous) + _rows(current)
    if isinstance(previous, ReconstructedTable) and isinstance(current, ReconstructedTable):
        cells = list(previous.cells) + [_cell_from_any(cell, row_offset) for cell in current.cells]
        table_id = previous.table_id
        for index, cell in enumerate(cells):
            cell.row_id = f"{table_id}:r{cell.row}"; cell.is_continuation = cell.row >= row_offset
            if cell.column < len(previous.column_keys): cell.column_key = previous.column_keys[cell.column]
            cells[index] = cell
        return replace(previous, end_page=current.end_page, page_spans=list(previous.page_spans) + list(current.page_spans), rows=merged_rows, cells=cells, quality_flags=sorted(set(previous.quality_flags + current.quality_flags)), source_table_ids=list(dict.fromkeys(previous.source_table_ids + current.source_table_ids)), continuation_reason=list(dict.fromkeys(previous.continuation_reason + reasons)), confidence=min(value for value in (previous.confidence, current.confidence, score) if value is not None))
    output = dict(previous)
    output["end_page"] = current.get("end_page", current.get("start_page", output.get("end_page")))
    output["rows"] = merged_rows
    output["page_spans"] = list(previous.get("page_spans", [])) + list(current.get("page_spans", []))
    if not output["page_spans"]:
        output["page_spans"] = [
            {"page": previous.get("start_page", previous.get("page", 1)), "bbox": previous.get("bbox")},
            {"page": current.get("start_page", current.get("page", 1)), "bbox": current.get("bbox")},
        ]
    output["source_table_ids"] = list(dict.fromkeys(list(previous.get("source_table_ids", [])) + [current.get("table_id")]))
    output["continuation_reason"] = list(dict.fromkeys(list(previous.get("continuation_reason", [])) + reasons))
    scores = [value for value in (previous.get("confidence"), current.get("confidence"), score) if value is not None]
    output["confidence"] = min(scores) if scores else score
    return output


def merge_cross_page_tables(tables: Iterable[ReconstructedTable | Mapping[str, Any]], *, max_gap_pages: int = 1, min_score: float = 0.72) -> list[ReconstructedTable | dict[str, Any]]:
    """Merge confident adjacent candidates and mark uncertain links."""
    ordered = sorted(list(tables), key=lambda item: (str(_value(item, "doc_id", "")), int(_value(item, "start_page", 0))))
    output: list[ReconstructedTable | dict[str, Any]] = []
    for candidate in ordered:
        if not output: output.append(candidate); continue
        previous = output[-1]
        previous_doc = _value(previous, "doc_id", None)
        candidate_doc = _value(candidate, "doc_id", None)
        previous_table_id = str(_value(previous, "table_id", ""))
        candidate_table_id = str(_value(candidate, "table_id", ""))
        previous_family = previous_table_id.rsplit(":p", 1)[0] if ":p" in previous_table_id else previous_table_id
        candidate_family = candidate_table_id.rsplit(":p", 1)[0] if ":p" in candidate_table_id else candidate_table_id
        same_doc = previous_doc == candidate_doc and previous_doc is not None
        same_doc = same_doc or (previous_doc is None and candidate_doc is None and previous_family and previous_family == candidate_family)
        score, reasons = score_continuation(previous, candidate, max_gap_pages=max_gap_pages)
        family_match = bool(previous_family and previous_family == candidate_family)
        if same_doc and (score >= min_score or (family_match and score >= 0.55)):
            output[-1] = _merge_pair(previous, candidate, reasons, score); continue
        if same_doc and score > 0:
            if isinstance(previous, ReconstructedTable): previous.quality_flags = sorted(set(previous.quality_flags + ["continuation_uncertain"])); previous.continuation_reason = list(dict.fromkeys(previous.continuation_reason + reasons))
            else: previous["quality_flags"] = list(dict.fromkeys(list(previous.get("quality_flags", [])) + ["continuation_uncertain"])); previous["continuation_reason"] = list(dict.fromkeys(list(previous.get("continuation_reason", [])) + reasons))
        output.append(candidate)
    return output


merge_tables_across_pages = merge_cross_page_tables


