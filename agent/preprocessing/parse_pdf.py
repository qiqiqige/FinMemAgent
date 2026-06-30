from __future__ import annotations

"""PDF parser with fallback chain: PyMuPDF → (optional) Docling / MinerU."""

import json
from pathlib import Path
from typing import Any

from agent.schemas import BlockRecord


def _read_pdf_pymupdf(path: Path) -> list[dict[str, Any]]:
    """Extract text blocks page-by-page using PyMuPDF (fitz)."""
    import fitz
    doc = fitz.open(str(path))
    blocks: list[dict[str, Any]] = []
    for page_num, page in enumerate(doc, start=1):
        text = page.get_text("text")
        if not text or not text.strip():
            continue
        # Split into paragraphs (double-newline boundaries)
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        for i, para in enumerate(paragraphs):
            if len(para) < 10:
                # Merge very short fragments with previous paragraph
                if blocks:
                    blocks[-1]["text"] += "\n" + para
                    continue
                else:
                    continue
            blocks.append({
                "block_id": f"{path.stem}_p{page_num}_b{i}",
                "doc_id": path.stem,
                "page": page_num,
                "text": para,
                "block_type": "paragraph",
                "heading_path": [],
            })
    doc.close()
    return blocks


def _read_pdf_docling(path: Path) -> list[dict[str, Any]]:
    """Extract blocks using Docling (if available)."""
    try:
        from docling.document_converter import DocumentConverter
        converter = DocumentConverter()
        result = converter.convert(str(path))
        doc = result.document
        blocks: list[dict[str, Any]] = []
        for i, item in enumerate(doc.iterate_items()):
            blocks.append({
                "block_id": f"{path.stem}_dl_{i}",
                "doc_id": path.stem,
                "page": getattr(item, "page", 1),
                "text": item.text if hasattr(item, "text") else str(item),
                "block_type": "paragraph",
                "heading_path": [],
            })
        return blocks
    except ImportError:
        return []
    except Exception:
        return []


def parse_pdf(
    path: str | Path,
    *,
    use_docling: bool = False,
    use_structure: bool = True,
) -> list[BlockRecord]:
    """Parse a single PDF into block records.

    Strategy:
    1. Structure-aware V2 parser (headings, tables, clauses) — default.
    2. Legacy PyMuPDF flat-text parser — fallback.
    3. Docling (optional).
    4. Raw text read — ultimate fallback.

    Returns list of BlockRecord sorted by page then position.
    """
    path = Path(path)
    raw_blocks: list[dict[str, Any]] = []

    # Primary: Structure-aware V2 parser
    if use_structure:
        try:
            from agent.preprocessing.parse_pdf_v2 import parse_pdf_v2
            raw_blocks = parse_pdf_v2(path)
        except ImportError:
            pass
        except Exception:
            pass

    # Fallback: Legacy PyMuPDF flat parser
    if not raw_blocks:
        try:
            raw_blocks = _read_pdf_pymupdf(path)
        except ImportError:
            pass
        except Exception:
            pass

    # Optional: Docling
    if not raw_blocks and use_docling:
        raw_blocks = _read_pdf_docling(path)

    if not raw_blocks:
        # Ultimate fallback: read raw text
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            raw_blocks = [{
                "block_id": f"{path.stem}_raw",
                "doc_id": path.stem,
                "page": 1,
                "text": text[:200000],
                "block_type": "paragraph",
                "heading_path": [],
            }]
        except Exception:
            raw_blocks = []

    blocks: list[BlockRecord] = []
    for rb in raw_blocks:
        blocks.append(BlockRecord(
            block_id=rb["block_id"],
            doc_id=rb["doc_id"],
            page=rb.get("page", 1),
            text=rb.get("text", ""),
            block_type=rb.get("block_type", "paragraph"),
            heading_path=rb.get("heading_path", []),
        ))
    return blocks
