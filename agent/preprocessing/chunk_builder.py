from __future__ import annotations

"""Semantic chunk builder — never splits inside clauses, keeps tables whole."""

import re
from typing import Any

from agent.schemas import BlockRecord, ChunkRecord, TableRecord


# Clause boundary patterns
_CLAUSE_START = re.compile(r"第\s*[零〇一二两三四五六七八九十百千万\d]+\s*(?:条|款|节|章)")
_SECTION_START = re.compile(r"(?:^|\n)\s*(?:[一二三四五六七八九十]+、|[（(][一二三四五六七八九十]+[）)])")

# Minimum / maximum chunk sizes (characters) — increased for better context
MIN_CHUNK = 400
MAX_CHUNK = 2000
# Overlap between adjacent chunks (characters) to prevent information loss at boundaries
OVERLAP_CHARS = 100


def _detect_chunk_type(text: str, block_type: str) -> str:
    """Determine chunk type from content analysis."""
    if block_type == "table":
        return "table"
    if _CLAUSE_START.search(text):
        return "clause"
    if _SECTION_START.search(text) and len(text) < 200:
        return "heading"
    # Heuristic: short text (<100 chars) starting with number/bullet/CJK numeral
    if len(text) < 100:
        if re.match(r'^\s*[\d一二三四五六七八九十]+[、.．）\)\s]', text):
            return "heading"
        if re.match(r'^\s*[（(][一二三四五六七八九十\d]+[）)]', text):
            return "heading"
    return "paragraph"


def build_chunks(
    blocks: list[BlockRecord],
    doc_id: str = "",
    domain: str = "",
    min_chars: int = MIN_CHUNK,
    max_chars: int = MAX_CHUNK,
    overlap_chars: int = OVERLAP_CHARS,
) -> list[ChunkRecord]:
    """Build semantic chunks from parsed blocks.

    Rules:
    1. Never split inside a clause (第X条 boundaries)
    2. Keep tables as whole chunks (max_chars relaxed for tables)
    3. Section headings start new chunks
    4. Merge small adjacent chunks when possible (both directions)
    5. Pass through heading_path from block-level metadata
    6. Add overlap context from previous chunk to prevent boundary info loss

    Domain-specific overrides:
    - regulatory: max_chars = 2000 (longer clauses)
    - insurance: max_chars = 1800 (policy clauses with calculations)
    """
    # Domain-specific max chars — increased for better context retention
    domain_max: dict[str, int] = {
        "regulatory": 2000,           # Long legal clauses need full context
        "insurance": 1800,            # Policy clauses with calculations
        "financial_reports": 1600,    # Annual report sections
        "financial_contracts": 2000,  # Bond prospectus sections
        "research": 1600,             # Industry report sections
    }
    effective_max = domain_max.get(domain, max_chars)
    chunks: list[ChunkRecord] = []
    current_text = ""
    current_pages: list[int] = []
    current_heading: list[str] = []
    current_type = "paragraph"
    chunk_idx = 0
    prev_tail = ""  # Last overlap_chars of previous chunk for overlap

    def _flush() -> None:
        nonlocal chunk_idx, prev_tail
        if not current_text.strip():
            return
        text_out = current_text.strip()
        # Prepend overlap from previous chunk
        if prev_tail and not text_out.startswith(prev_tail):
            text_out = prev_tail + "\n...(上文衔接)...\n" + text_out
        chunks.append(ChunkRecord(
            chunk_id=f"{doc_id}_c{chunk_idx}",
            doc_id=doc_id,
            domain=domain,
            pages=sorted(set(current_pages)),
            heading_path=list(current_heading),
            text=text_out,
            chunk_type=current_type,
            token_estimate=len(text_out),
        ))
        # Save tail for next chunk overlap
        if len(current_text.strip()) > overlap_chars:
            prev_tail = current_text.strip()[-overlap_chars:]
        chunk_idx += 1

    for block in blocks:
        text = block.text.strip()
        if not text:
            continue

        block_type = _detect_chunk_type(text, block.block_type)

        # Force flush on section heading or clause boundary
        force_new = bool(_SECTION_START.match(text)) or bool(_CLAUSE_START.search(text[:60]))
        # Table blocks always start a new chunk
        if block_type == "table":
            force_new = True
        # Force flush if current chunk would exceed max
        table_max = max_chars * 3  # tables can be much larger
        limit = table_max if block_type == "table" or current_type == "table" else effective_max
        would_exceed = len(current_text) + len(text) + 1 > limit and len(current_text) >= min_chars

        if force_new or would_exceed:
            _flush()
            current_text = text
            current_pages = [block.page]
            current_heading = list(block.heading_path) if block.heading_path else []
            current_type = block_type
        else:
            if current_text:
                current_text += "\n" + text
            else:
                current_text = text
            if block.page not in current_pages:
                current_pages.append(block.page)
            if block.heading_path:
                current_heading = list(block.heading_path)

    _flush()

    # Merge small adjacent chunks (both directions)
    merged: list[ChunkRecord] = []
    for c in chunks:
        should_merge = False
        if merged:
            prev = merged[-1]
            # Merge if previous is too small OR current is too small
            prev_too_small = len(prev.text) < min_chars
            cur_too_small = len(c.text) < min_chars
            can_merge = prev.chunk_type != "table" and c.chunk_type != "table"
            can_merge = can_merge and not _CLAUSE_START.search(c.text[:60])
            if can_merge and (prev_too_small or cur_too_small):
                should_merge = True
                prev = merged.pop()
                merged.append(ChunkRecord(
                    chunk_id=prev.chunk_id,
                    doc_id=prev.doc_id,
                    domain=prev.domain,
                    pages=sorted(set(prev.pages + c.pages)),
                    heading_path=prev.heading_path or c.heading_path,
                    text=prev.text + "\n" + c.text,
                    chunk_type=prev.chunk_type,
                    token_estimate=prev.token_estimate + c.token_estimate,
                ))
        if not should_merge:
            merged.append(c)

    # Final pass: for very small remaining chunks, prepend as heading to next
    final: list[ChunkRecord] = []
    i = 0
    while i < len(merged):
        c = merged[i]
        if len(c.text) < 200 and i + 1 < len(merged):
            # Prepend this small chunk as heading context to next chunk
            next_c = merged[i + 1]
            next_c = ChunkRecord(
                chunk_id=next_c.chunk_id,
                doc_id=next_c.doc_id,
                domain=next_c.domain,
                pages=sorted(set(c.pages + next_c.pages)),
                heading_path=c.heading_path or next_c.heading_path,
                text=c.text + "\n" + next_c.text,
                chunk_type=next_c.chunk_type,
                token_estimate=len(c.text) + next_c.token_estimate,
            )
            final.append(next_c)
            i += 2
        else:
            final.append(c)
            i += 1

    return final
