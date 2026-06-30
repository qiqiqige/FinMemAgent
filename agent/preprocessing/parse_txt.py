from __future__ import annotations

"""Plain-text regulation parser.

Handles ~6 TXT files under ``raw/regulatory/txt/``.
These are plain-text Chinese regulations with clear chapter/clause structure
(第X章, 第X条 patterns).  Outputs BlockRecords with ``block_type="clause"``
and populated ``heading_path``.
"""

import re
from pathlib import Path
from typing import Any


_CHAPTER_RE = re.compile(r"第\s*[零〇一二两三四五六七八九十百千万\d]+\s*章")
_SECTION_RE = re.compile(r"第\s*[零〇一二两三四五六七八九十百千万\d]+\s*节")
_CLAUSE_RE = re.compile(r"第\s*[零〇一二两三四五六七八九十百千万\d]+\s*条")


def parse_txt(path: str | Path) -> list[dict[str, Any]]:
    """Parse a plain-text regulation file.

    Args:
        path: Path to the .txt file.

    Returns:
        List of block dicts with ``block_id``, ``doc_id``, ``page``,
        ``text``, ``block_type`` (clause / heading), and ``heading_path``.
    """
    path = Path(path)
    doc_id = path.stem

    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []

    if not raw.strip():
        return []

    # Split into paragraphs
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", raw) if p.strip()]

    blocks: list[dict[str, Any]] = []
    heading_stack: list[str] = []
    bidx = 0

    for para in paragraphs:
        # Try to split on newlines within the paragraph (some TXT files use
        # single newlines between clauses)
        sub_paras = [s.strip() for s in re.split(r"\n", para) if s.strip()]
        if len(sub_paras) == 1:
            sub_paras = [para]

        for sp in sub_paras:
            if not sp.strip():
                continue

            btype = "paragraph"
            text = sp.strip()

            # Detect chapter heading
            if _CHAPTER_RE.search(text):
                btype = "heading"
                # Reset heading stack for new chapter
                heading_stack = [text[:100]]
            elif _SECTION_RE.search(text):
                btype = "heading"
                # Pop to chapter level then push section
                while len(heading_stack) > 1:
                    heading_stack.pop()
                heading_stack.append(text[:100])
            elif _CLAUSE_RE.search(text):
                btype = "clause"
            elif len(text) < 120 and (
                re.match(r"^[一二三四五六七八九十]+[、，．.]", text)
                or re.match(r"^[（(][一二三四五六七八九十]+[）)]", text)
            ):
                btype = "heading"

            blocks.append({
                "block_id": f"{doc_id}_b{bidx}",
                "doc_id": doc_id,
                "page": 1,
                "text": text,
                "block_type": btype,
                "heading_path": list(heading_stack),
            })
            bidx += 1

    return blocks
