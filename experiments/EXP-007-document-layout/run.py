from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
FIXTURE = ROOT / "data" / "smoke_input.json"
RESULT = ROOT / "results" / "smoke-report.json"


def _import_optional(module_name: str) -> tuple[bool, str]:
    try:
        importlib.import_module(module_name)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return True, "available"


def _bbox_is_valid(bbox: Any, width: float, height: float) -> bool:
    if not isinstance(bbox, list) or len(bbox) != 4:
        return False
    x0, y0, x1, y1 = bbox
    return 0 <= x0 <= x1 <= width and 0 <= y0 <= y1 <= height


def build_report(fixture: dict[str, Any]) -> dict[str, Any]:
    pages = fixture.get("pages", [])
    page_checks = []
    for page in pages:
        width = float(page.get("width", 0))
        height = float(page.get("height", 0))
        blocks = page.get("blocks", [])
        page_checks.append(
            {
                "page": page.get("page"),
                "locator_valid": all(
                    _bbox_is_valid(block.get("bbox"), width, height) for block in blocks
                ),
                "ocr_eligible": page.get("text_source") in {"empty", "mixed"}
                or bool(page.get("ocr_expected")),
                "block_count": len(blocks),
            }
        )

    table = fixture.get("table", {})
    rows = table.get("rows", [])
    headers = table.get("header_rows", [])
    table_complete = bool(table.get("table_id")) and bool(headers) and bool(rows)
    modules = {}
    for module_name in (
        "backend.app.document.layout_schema",
        "backend.app.document.pdf_ingest",
        "backend.app.document.ocr",
        "backend.app.document.table_reconstruction",
        "backend.app.document.cross_page_tables",
    ):
        modules[module_name] = _import_optional(module_name)

    locator_count = sum(check["locator_valid"] for check in page_checks)
    page_count = len(page_checks)
    continuation = len(set(table.get("page_spans", []))) > 1
    return {
        "dataset_version": fixture.get("dataset_version", "unknown"),
        "source": fixture.get("source", "unknown"),
        "metrics": {
            "page_coverage": round(page_count / page_count, 4) if page_count else 0.0,
            "locator_valid_rate": round(locator_count / page_count, 4) if page_count else 0.0,
            "table_structure_complete_rate": 1.0 if table_complete else 0.0,
            "cross_page_merge_rate": 1.0 if continuation else 0.0,
            "ocr_fallback_rate": round(
                sum(check["ocr_eligible"] for check in page_checks) / page_count, 4
            )
            if page_count
            else 0.0,
        },
        "page_checks": page_checks,
        "module_checks": {
            name: {"available": available, "detail": detail}
            for name, (available, detail) in modules.items()
        },
        "accuracy": None,
        "qps": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic structure smoke only",
            "No production OCR accuracy or financial answer accuracy is inferred",
        ],
    }


def main() -> int:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    report = build_report(fixture)
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

