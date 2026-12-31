from __future__ import annotations

import importlib
import inspect
from typing import Any

import pytest


def _get(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _module(name: str):
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        pytest.fail(f"document layout module is missing: {name}: {exc}")


def _call_with_supported_kwargs(fn, **kwargs):
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(**kwargs)
    accepts_var_kw = any(
        parameter.kind == inspect.Parameter.VAR_KEYWORD
        for parameter in signature.parameters.values()
    )
    if accepts_var_kw:
        return fn(**kwargs)
    supported = {key: value for key, value in kwargs.items() if key in signature.parameters}
    return fn(**supported)


def _make_pdf(*, blank_second_page: bool = False) -> bytes:
    fitz = pytest.importorskip("fitz")
    document = fitz.open()
    first = document.new_page(width=595, height=842)
    first.insert_text((48, 70), "主要财务数据")
    first.insert_text((48, 100), "单位：亿元")
    first.insert_text((48, 130), "项目 | 2025年 | 2024年")
    first.insert_text((48, 155), "营业收入 | 120 | 100")
    second = document.new_page(width=595, height=842)
    if not blank_second_page:
        second.insert_text((48, 100), "净利润 | 18 | 15")
    payload = document.tobytes()
    document.close()
    return payload


class _FakeOCR:
    engine = "fake-ocr"
    version = "0.0"

    def extract_page(self, *args, **kwargs):
        return {
            "text": "扫描页净利润 18 亿元",
            "blocks": [
                {
                    "text": "扫描页净利润 18 亿元",
                    "bbox": [48.0, 100.0, 300.0, 125.0],
                    "confidence": 0.91,
                }
            ],
            "confidence": 0.91,
        }

    def extract(self, *args, **kwargs):
        return self.extract_page(*args, **kwargs)


class _FailingOCR:
    def extract_page(self, *args, **kwargs):
        raise RuntimeError("fake OCR unavailable")

    def extract(self, *args, **kwargs):
        raise RuntimeError("fake OCR unavailable")


def _parse_pdf(raw: bytes, ocr: Any = None):
    module = _module("backend.app.document.pdf_ingest")
    kwargs = {
        "raw": raw,
        "data": raw,
        "pdf_bytes": raw,
        "filename": "smoke.pdf",
        "doc_id": "layout-smoke",
        "enable_ocr": ocr is not None,
        "ocr_adapter": ocr,
        "ocr_provider": ocr,
    }
    for name in ("parse_pdf_bytes", "ingest_pdf_bytes", "parse_bytes", "ingest_bytes"):
        fn = getattr(module, name, None)
        if callable(fn):
            try:
                return _call_with_supported_kwargs(fn, **kwargs)
            except TypeError:
                continue
    for name in ("PdfIngestor", "PDFIngestor", "DocumentLayoutIngestor", "DocumentPdfIngestor"):
        cls = getattr(module, name, None)
        if cls is None:
            continue
        try:
            instance = _call_with_supported_kwargs(
                cls, ocr_adapter=ocr, ocr_provider=ocr, enable_ocr=ocr is not None
            )
        except TypeError:
            instance = cls()
        for method_name in ("parse_bytes", "ingest_bytes", "parse", "ingest"):
            method = getattr(instance, method_name, None)
            if callable(method):
                return _call_with_supported_kwargs(method, **kwargs)
    pytest.fail(
        "pdf_ingest must expose parse_pdf_bytes/ingest_pdf_bytes or a PdfIngestor class"
    )


def _reconstruct_table():
    module = _module("backend.app.document.table_reconstruction")
    rows = [
        ["项目", "2025年", "2024年"],
        ["营业收入", "120", "100"],
        ["净利润", "18", "15"],
    ]
    kwargs = {
        "rows": rows,
        "grid": rows,
        "page": 1,
        "page_number": 1,
        "bbox": (48.0, 112.0, 540.0, 180.0),
        "caption": "主要财务数据",
        "title": "主要财务数据",
        "unit": "亿元",
        "table_id": "table:main-financials",
    }
    for name in ("reconstruct_table", "build_table", "table_from_rows"):
        fn = getattr(module, name, None)
        if callable(fn):
            return _call_with_supported_kwargs(fn, **kwargs)
    cls = getattr(module, "TableReconstructor", None)
    if cls is not None:
        instance = cls()
        for name in ("reconstruct", "build", "from_rows"):
            fn = getattr(instance, name, None)
            if callable(fn):
                return _call_with_supported_kwargs(fn, **kwargs)
    pytest.fail("table_reconstruction must expose reconstruct_table or TableReconstructor")


def test_pdf_ingest_emits_page_ids_and_valid_bbox_locators():
    result = _parse_pdf(_make_pdf())
    pages = _get(result, "pages", [])
    assert len(pages) == 2
    assert all(_get(page, "page", 0) >= 1 for page in pages)
    assert all(_get(page, "page_id", "") for page in pages)
    for page in pages:
        width = float(_get(page, "width", 595.0) or 595.0)
        height = float(_get(page, "height", 842.0) or 842.0)
        for block in _get(page, "blocks", []) or []:
            bbox = _get(block, "bbox", None)
            if bbox is None:
                continue
            assert len(bbox) == 4
            assert 0 <= bbox[0] <= bbox[2] <= width
            assert 0 <= bbox[1] <= bbox[3] <= height


def test_pdf_ingest_ocr_fallback_emits_text_and_source_metadata():
    result = _parse_pdf(_make_pdf(blank_second_page=True), _FakeOCR())
    pages = _get(result, "pages", [])
    assert len(pages) == 2
    second = pages[1]
    source = str(_get(second, "text_source", "")).lower()
    assert source in {"ocr", "mixed"}
    assert "净利润" in str(_get(second, "text", ""))
    assert _get(second, "ocr_confidence", None) is not None


def test_pdf_ingest_ocr_failure_is_soft_and_records_warning():
    result = _parse_pdf(_make_pdf(blank_second_page=True), _FailingOCR())
    pages = _get(result, "pages", [])
    warnings = [str(item).lower() for item in (_get(result, "warnings", []) or [])]
    assert len(pages) == 2
    assert warnings or any(_get(page, "warnings", []) for page in pages)
    assert any("ocr" in item for item in warnings) or any(
        "ocr" in str(_get(page, "warnings", [])).lower() for page in pages
    )


def test_table_reconstruction_binds_header_unit_and_cell_coordinates():
    table = _reconstruct_table()
    headers = _get(table, "headers", None) or _get(table, "column_keys", None)
    cells = _get(table, "cells", [])
    assert headers
    assert any("2025" in str(item) for item in headers)
    assert _get(table, "unit", "") == "亿元"
    assert len(cells) >= 6
    assert all(_get(cell, "row", _get(cell, "row_id", None)) is not None for cell in cells)


def test_cross_page_merge_keeps_spans_and_explainable_reason():
    module = _module("backend.app.document.cross_page_tables")
    first = {
        "table_id": "table:main-financials:p1",
        "page": 1,
        "start_page": 1,
        "end_page": 1,
        "headers": ["项目", "2025年", "2024年"],
        "rows": [["营业收入", "120", "100"]],
        "unit": "亿元",
        "bbox": [48, 112, 540, 180],
    }
    second = {
        "table_id": "table:main-financials:p3",
        "page": 3,
        "start_page": 3,
        "end_page": 3,
        "headers": ["项目", "2025年", "2024年"],
        "rows": [["净利润", "18", "15"]],
        "unit": "亿元",
        "bbox": [48, 96, 540, 150],
    }
    merger = None
    for name in ("merge_cross_page_tables", "merge_tables", "merge_continuations"):
        candidate = getattr(module, name, None)
        if callable(candidate):
            merger = candidate
            break
    if merger is None:
        cls = getattr(module, "CrossPageTableMerger", None)
        if cls is not None:
            instance = cls()
            for name in ("merge", "merge_tables"):
                candidate = getattr(instance, name, None)
                if callable(candidate):
                    merger = candidate
                    break
    if merger is None:
        pytest.fail("cross_page_tables must expose merge_cross_page_tables or CrossPageTableMerger")
    merged = _call_with_supported_kwargs(merger, tables=[first, second], max_gap_pages=2)
    if isinstance(merged, tuple):
        merged = merged[0]
    assert merged
    result = merged[0] if isinstance(merged, list) else merged
    spans = _get(result, "page_spans", None) or _get(result, "pages", None)
    assert spans and len(spans) >= 2
    reason = str(
        _get(result, "continuation_reason", "")
        or _get(result, "merge_reason", "")
        or _get(result, "metadata", {})
    ).lower()
    assert reason or _get(result, "continuation_of", None)
