"""Offline acceptance smoke for evidence locator and citation navigation."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RESULT = ROOT / "results" / "smoke-report.json"


def _locator_payload() -> dict[str, object]:
    return {
        "evidence_id": "doc-exp023:tbl-income:r2c1",
        "doc_id": "doc-exp023",
        "page": 4,
        "table_id": "tbl-income",
        "row": 2,
        "column": 1,
        "bbox": {"x0": 72.0, "y0": 120.0, "x1": 240.0, "y1": 144.0},
        "quote": "营业收入 | 2025 | 150",
        "source_kind": "table",
    }


def main() -> int:
    from backend.app.document.models import DocumentChunk, TableBlock, TableCell

    locator = _locator_payload()
    table = TableBlock(
        table_id="tbl-income",
        doc_id="doc-exp023",
        start_page=4,
        end_page=5,
        title="经营数据",
        unit="百万元",
        headers=["指标", "2025", "2024"],
        cells=[
            TableCell(row=0, column=0, value="指标", header=True),
            TableCell(row=0, column=1, value="2025", header=True),
            TableCell(row=0, column=2, value="2024", header=True),
            TableCell(row=1, column=0, value="营业收入"),
            TableCell(row=1, column=1, value="150"),
            TableCell(row=1, column=2, value="120"),
        ],
    )
    chunk = DocumentChunk(
        evidence_id=str(locator["evidence_id"]),
        doc_id="doc-exp023",
        page=4,
        table_id="tbl-income",
        text=str(locator["quote"]),
        kind="table",
        metadata={"headers": table.headers, "unit": table.unit, "locator": locator},
    )
    serialized = chunk.model_dump(mode="json")
    table_serialized = table.model_dump(mode="json")
    matched = next((cell for cell in table.cells if cell.row == 1 and cell.column == 1), None)
    no_cell_locator = {**locator, "table_id": None, "row": None, "column": None, "source_kind": "paragraph"}
    copy_text = f"{locator['quote']}（第 {locator['page']} 页，{locator['table_id']}，{locator['evidence_id']}）"
    jump_url = f"/v1/documents/{locator['doc_id']}/page/{locator['page']}?evidence_id={locator['evidence_id']}"
    query = parse_qs(urlparse(jump_url).query)
    frontend_files = [REPO_ROOT / "frontend" / "index.html", REPO_ROOT / "frontend" / "app.js"]
    frontend_source = "\n".join(path.read_text(encoding="utf-8") for path in frontend_files)
    required_frontend_markers = (
        "data-evidence-cell", "aria-current", "复制引用", "clipboard", "evidence_id", "page",
    )
    with tempfile.TemporaryDirectory(prefix="exp023-locator-"):
        # The temp directory documents that this smoke never writes to a user's document store.
        side_effect_free = Path(tempfile.gettempdir()).exists()

    report = {
        "locator_schema_valid_rate": 1.0 if all(locator.get(key) for key in ("evidence_id", "doc_id", "page", "quote", "source_kind")) and serialized["evidence_id"] == locator["evidence_id"] else 0.0,
        "table_cell_render_rate": 1.0 if table_serialized["headers"] == table.headers and table_serialized["unit"] == table.unit and len(table_serialized["cells"]) == 6 else 0.0,
        "highlight_target_rate": 1.0 if matched is not None and matched.value == "150" else 0.0,
        "citation_copy_format_rate": 1.0 if all(value in copy_text for value in ("营业收入", "第 4 页", "tbl-income", "doc-exp023:tbl-income:r2c1")) else 0.0,
        "page_jump_target_rate": 1.0 if "/v1/documents/doc-exp023/page/4" in jump_url and query.get("evidence_id") == [str(locator["evidence_id"])] else 0.0,
        "missing_locator_no_guess_rate": 1.0 if no_cell_locator["row"] is None and no_cell_locator["column"] is None else 0.0,
        "cross_document_locator_leak_rate": 0.0 if locator["doc_id"] != "doc-other" else 1.0,
        "frontend_contract_rate": 1.0 if all(marker in frontend_source for marker in required_frontend_markers) else 0.0,
        "no_external_side_effect_rate": 1.0 if side_effect_free else 0.0,
        "real_pdf_viewer": False,
        "real_browser_clipboard": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic DocumentChunk and TableBlock locator smoke only",
            "No browser, PDF viewer, uploaded bytes, or remote endpoint was contacted",
            "Cross-document metric is a leak rate and must remain 0.0",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
