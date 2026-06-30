from __future__ import annotations

"""Structure-aware PDF parser V2.

Replaces the flat ``page.get_text("text")`` extraction with block-level
``page.get_text("dict")`` that preserves:

- Heading hierarchy (font-size clustering → 3–4 tiers)
- Table detection (``page.find_tables()`` → markdown)
- Page-number / header / footer filtering
- Clause / section boundary marking (第X章/条/款/节 patterns)

Falls back to the legacy ``_read_pdf_pymupdf()`` path when structure-aware
parsing fails.
"""

import re
from collections import Counter
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Font-size heading detection
# ---------------------------------------------------------------------------

def _cluster_font_sizes(
    sizes: list[float],
    n_clusters: int = 3,
) -> list[float]:
    """Cluster font sizes into *n_clusters* tiers, returning tier boundaries.

    Simple histogram-based clustering: sorts unique sizes, finds the largest
    gaps, and uses them as boundaries. Returns ``[threshold_h1, threshold_h2, ...]``
    sorted descending.
    """
    unique = sorted(set(sizes), reverse=True)  # largest first
    if len(unique) <= n_clusters:
        # Pad with lowest size
        return unique + [unique[-1]] * (n_clusters - len(unique))

    # Find the N-1 largest gaps between adjacent sorted sizes
    gaps = [(unique[i] - unique[i + 1], i) for i in range(len(unique) - 1)]
    gaps.sort(reverse=True, key=lambda x: x[0])

    # Split points (indices into unique list) — first n_clusters-1 largest gaps
    split_indices = sorted([g[1] for g in gaps[:n_clusters - 1]])

    thresholds: list[float] = []
    prev = 0
    for idx in split_indices:
        # Average of the two sizes at the gap
        thresholds.append((unique[idx] + unique[idx + 1]) / 2.0)
        prev = idx + 1
    # Add a low threshold to catch body text
    if thresholds:
        thresholds.append(thresholds[-1] * 0.5)
    return thresholds


def _heading_tier(size: float, thresholds: list[float]) -> int:
    """Return 0-based heading tier (0 = largest, n = smallest/body)."""
    for i, t in enumerate(thresholds):
        if size >= t:
            return i
    return len(thresholds)  # body text


# ---------------------------------------------------------------------------
# Table extraction
# ---------------------------------------------------------------------------

def _extract_tables(page: Any, page_num: int, doc_id: str) -> list[dict[str, Any]]:
    """Extract tables from a PyMuPDF page using ``find_tables()``.

    Returns a list of table-block dicts with markdown representation.
    Each entry is compatible with the BlockRecord / TableRecord schemas.
    """
    tables: list[dict[str, Any]] = []
    try:
        found = page.find_tables()
    except Exception:
        return tables

    if not found or not hasattr(found, "tables"):
        return tables

    for ti, table in enumerate(found.tables):
        try:
            cells = table.extract()
            if not cells or len(cells) < 2:
                continue

            headers = cells[0] if cells else []
            rows = cells[1:] if len(cells) > 1 else []

            # Build markdown table
            md_lines: list[str] = []
            if headers:
                md_lines.append("| " + " | ".join(str(h) for h in headers) + " |")
                md_lines.append("|" + "|".join(["---"] * len(headers)) + "|")
            for row in rows:
                padded = list(row) + [""] * (len(headers) - len(row))
                md_lines.append("| " + " | ".join(str(c) for c in padded[:len(headers)]) + " |")

            markdown = "\n".join(md_lines)
            caption = f"Table {ti + 1} (page {page_num})"

            tables.append({
                "block_id": f"{doc_id}_p{page_num}_t{ti}",
                "doc_id": doc_id,
                "page": page_num,
                "text": markdown,
                "block_type": "table",
                "heading_path": [],
                # Extra table metadata for table_index
                "table_md": markdown,
                "table_headers": [str(h) for h in headers],
                "table_caption": caption,
            })
        except Exception:
            continue

    return tables


# ---------------------------------------------------------------------------
# Header / footer detection
# ---------------------------------------------------------------------------

def _is_boilerplate(text: str, page_top_bottom_texts: set[str]) -> bool:
    """Return True if *text* looks like a repeating header/footer line."""
    if not text.strip():
        return True
    # Pure page number
    if re.match(r'^\s*\d{1,4}\s*$', text):
        return True
    # Appears on many pages
    if text.strip() in page_top_bottom_texts:
        return True
    return False


def _collect_boilerplate_candidates(all_pages_blocks: list[list[dict[str, Any]]]) -> set[str]:
    """Collect text snippets that appear near the top/bottom of >50% of pages."""
    if len(all_pages_blocks) < 3:
        return set()

    candidates: Counter = Counter()
    for page_blocks in all_pages_blocks:
        seen_on_page: set[str] = set()
        for b in page_blocks[:3]:  # first 3 blocks
            txt = b.get("text", "").strip()
            if txt:
                seen_on_page.add(txt)
        for b in page_blocks[-3:]:  # last 3 blocks
            txt = b.get("text", "").strip()
            if txt:
                seen_on_page.add(txt)

        for txt in seen_on_page:
            candidates[txt] += 1

    threshold = len(all_pages_blocks) * 0.5
    return {txt for txt, cnt in candidates.items() if cnt >= threshold}


# ---------------------------------------------------------------------------
# Clause / section patterns
# ---------------------------------------------------------------------------

_CLAUSE_RE = re.compile(
    r"第\s*[零〇一二两三四五六七八九十百千万\d]+\s*(?:条|款|节|章|编|部分)"
)
_SECTION_RE = re.compile(
    r"(?:^|\n)\s*(?:[一二三四五六七八九十]+[、，．.]|"
    r"[（(][一二三四五六七八九十]+[）)]|"
    r"第[一二三四五六七八九十]+[章节编])"
)


def _detect_block_type_v2(text: str, font_size: float, body_threshold: float) -> str:
    """Classify a text block."""
    if _CLAUSE_RE.search(text):
        return "clause"
    if font_size > body_threshold and len(text) < 200:
        return "heading"
    return "paragraph"


# ---------------------------------------------------------------------------
# Main V2 parser
# ---------------------------------------------------------------------------

def parse_pdf_v2(path: Path) -> list[dict[str, Any]]:
    """Structure-aware PDF parser.

    Returns a list of block dicts with ``block_id``, ``doc_id``, ``page``,
    ``text``, ``block_type``, ``heading_path``, and optional table fields.
    """
    import fitz

    doc_id = path.stem
    doc = fitz.open(str(path))

    # ----- Pass 1: collect all font sizes for clustering --------------------
    all_sizes: list[float] = []
    all_pages_raw: list[list[dict[str, Any]]] = []

    for page_num, page in enumerate(doc, start=1):
        page_blocks: list[dict[str, Any]] = []
        try:
            pagedict = page.get_text("dict")
        except Exception:
            all_pages_raw.append(page_blocks)
            continue

        for block in pagedict.get("blocks", []):
            if block.get("type") != 0:  # text block
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    sz = span.get("size", 10.0)
                    if sz > 3.0:  # ignore tiny / invalid sizes
                        all_sizes.append(sz)
        # We'll re-parse pages in pass 2

    if not all_sizes:
        doc.close()
        return []  # no text found, fallback to legacy

    # ----- Cluster font sizes into heading tiers ----------------------------
    thresholds = _cluster_font_sizes(all_sizes, n_clusters=3)
    body_threshold = thresholds[-1] if thresholds else 8.0

    # ----- Collect boilerplate candidates -----------------------------------
    # (lightweight pass: just grab first/last text per page)
    boilerplate_input: list[list[dict[str, Any]]] = []
    for page_num, page in enumerate(doc, start=1):
        try:
            pagedict = page.get_text("dict")
        except Exception:
            boilerplate_input.append([])
            continue
        page_first_last: list[dict[str, Any]] = []
        blocks = pagedict.get("blocks", [])
        for blk in blocks[:2] + blocks[-2:]:
            if blk.get("type") != 0:
                continue
            txt = "".join(s.get("text", "") for line in blk.get("lines", [])
                          for s in line.get("spans", []))
            page_first_last.append({"text": txt})
        boilerplate_input.append(page_first_last)

    boilerplate_set = _collect_boilerplate_candidates(boilerplate_input)

    # ----- Pass 2: extract blocks with structure ----------------------------
    all_blocks: list[dict[str, Any]] = []
    heading_stack: list[str] = []  # current heading path

    for page_num, page in enumerate(doc, start=1):
        try:
            pagedict = page.get_text("dict")
        except Exception:
            continue

        page_blocks: list[dict[str, Any]] = []
        block_idx = 0

        # Extract tables first (so we can skip those regions in text extraction)
        tables = _extract_tables(page, page_num, doc_id)

        for block in pagedict.get("blocks", []):
            if block.get("type") != 0:  # image / other — skip
                continue

            # Collect text from all spans in this block
            spans_text: list[str] = []
            max_font_size = 0.0
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    t = span.get("text", "")
                    if t.strip():
                        spans_text.append(t.strip())
                    sz = span.get("size", 10.0)
                    if sz > max_font_size:
                        max_font_size = sz

            text = " ".join(spans_text)
            if not text.strip():
                continue

            # Boilerplate filter
            if _is_boilerplate(text, boilerplate_set):
                continue

            # Determine block type
            btype = _detect_block_type_v2(text, max_font_size, body_threshold)

            # Update heading stack
            tier = _heading_tier(max_font_size, thresholds)
            if btype == "heading" or (tier < len(thresholds) and len(text) < 150):
                # Pop heading stack to match current tier depth
                while len(heading_stack) >= tier + 1 and heading_stack:
                    heading_stack.pop()
                heading_stack.append(text[:80])
                btype = "heading"

            page_blocks.append({
                "block_id": f"{doc_id}_p{page_num}_b{block_idx}",
                "doc_id": doc_id,
                "page": page_num,
                "text": text,
                "block_type": btype,
                "heading_path": list(heading_stack),
            })
            block_idx += 1

        # Insert tables into the block stream (after the text blocks of the page)
        for t in tables:
            t["heading_path"] = list(heading_stack)
        page_blocks.extend(tables)

        all_blocks.extend(page_blocks)

    doc.close()

    # ----- Parse quality diagnostics -------------------------------------------
    # Log key quality metrics for monitoring and debugging
    import logging
    logger = logging.getLogger("parse_pdf_v2")

    total_blocks = len(all_blocks)
    if total_blocks == 0:
        logger.warning("parse_pdf_v2: No blocks extracted from %s", doc_id)
        return all_blocks

    # Count by type
    type_counts: dict[str, int] = {}
    heading_count = 0
    table_count = 0
    clause_count = 0
    para_count = 0
    for b in all_blocks:
        bt = b.get("block_type", "paragraph")
        type_counts[bt] = type_counts.get(bt, 0) + 1
        if bt == "heading":
            heading_count += 1
        elif bt == "table":
            table_count += 1
        elif bt == "clause":
            clause_count += 1
        else:
            para_count += 1

    total_pages = len({b.get("page", 0) for b in all_blocks})
    total_chars = sum(len(b.get("text", "")) for b in all_blocks)
    blocks_per_page = total_blocks / max(total_pages, 1)

    # Heading quality: what % of blocks are classified as heading?
    heading_pct = 100.0 * heading_count / total_blocks

    # Large font count vs body font count
    h1_count = sum(1 for b in all_blocks if b.get("block_type") == "heading"
                   and len(b.get("heading_path", [])) <= 1)
    h2_count = heading_count - h1_count

    quality_status = "ok"
    if total_chars < 500:
        quality_status = "low_text"
    elif heading_pct > 30:
        quality_status = "heading_heavy"  # Potential over-classification
    elif blocks_per_page < 3:
        quality_status = "sparse"

    logger.info(
        "parse_pdf_v2 quality [%s]: doc=%s, pages=%d, blocks=%d (%.1f/page), "
        "chars=%d, headings=%d(h1=%d,h2=%d,%.1f%%), tables=%d, clauses=%d, "
        "font_range=[%.1f-%.1f], body_threshold=%.1f, status=%s",
        doc_id[:40], doc_id, total_pages, total_blocks, blocks_per_page,
        total_chars, heading_count, h1_count, h2_count, heading_pct,
        table_count, clause_count,
        min(all_sizes) if all_sizes else 0, max(all_sizes) if all_sizes else 0,
        body_threshold, quality_status,
    )

    return all_blocks
