from __future__ import annotations

"""Evidence Packer V2 — Hierarchical, density-sorted evidence packaging.

Key improvements over V1:
- Hierarchical organization: doc → section heading → chunks
- Information density scoring: numeric×3 + entity×2 + keyword×1
- Smart truncation: keep numeric sentences + table rows, preserve clause integrity
- Dynamic chunk merging: same doc+section+adjacent pages
- Coverage-aware ordering: ensure each option has ≥2 evidence items upfront
"""

from typing import Any


def compute_density(text: str) -> float:
    """Compute information density score for a text chunk.

    Higher score = more information-dense (should be prioritized).

    Formula: count(numeric_values) * 3 + count(entities) * 2 + count(keywords) * 1
    """
    import re
    from agent.text_utils import extract_entities, tokenize

    # Count numeric values
    numeric_count = len(re.findall(r'\d+\.?\d*\s*(?:亿|万)?元?', text))
    # Count entities
    entities = extract_entities(text)
    # Count keywords
    keywords = tokenize(text)

    return numeric_count * 3.0 + len(entities) * 2.0 + len(keywords) * 1.0


def _group_by_doc_and_heading(
    chunks: list[dict[str, Any]],
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Group chunks by document ID, then by section heading.

    Returns: {doc_id: {heading_path: [chunks]}}
    """
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for c in chunks:
        doc_id = c.get("doc_id", "unknown")
        heading = c.get("heading_path", [])
        heading_key = " > ".join(heading) if heading else "(无章节)"

        if doc_id not in grouped:
            grouped[doc_id] = {}
        if heading_key not in grouped[doc_id]:
            grouped[doc_id][heading_key] = []
        grouped[doc_id][heading_key].append(c)
    return grouped


def _merge_redundant_chunks(
    chunks: list[dict[str, Any]],
    max_merged_chars: int = 2000,
) -> list[dict[str, Any]]:
    """Merge chunks from same doc+same heading+adjacent pages.

    Reduces [Ex] overhead while preserving content integrity.
    """
    if len(chunks) <= 1:
        return chunks

    merged: list[dict[str, Any]] = []
    current = dict(chunks[0])  # Copy first chunk
    current_pages = set(current.get("pages", []))

    for c in chunks[1:]:
        same_doc = c.get("doc_id") == current.get("doc_id")
        same_heading = c.get("heading_path") == current.get("heading_path")
        pages = set(c.get("pages", []))
        adjacent = current_pages and pages and (
            abs(min(pages) - max(current_pages)) <= 2
        )

        combined_len = len(current.get("text", "")) + len(c.get("text", ""))

        if same_doc and same_heading and adjacent and combined_len <= max_merged_chars:
            # Merge
            current["text"] = current.get("text", "") + "\n" + c.get("text", "")
            current_pages.update(pages)
            current["pages"] = sorted(current_pages)
            current["chunk_id"] = current.get("chunk_id", "") + "+" + c.get("chunk_id", "")
        else:
            merged.append(current)
            current = dict(c)
            current_pages = set(pages)

    merged.append(current)
    return merged


def pack_evidence_hierarchical(
    merged_chunks: list[dict[str, Any]],
    evidence_by_option: dict[str, list[dict[str, Any]]],
    options: dict[str, str],
    max_tokens: int = 6000,
    max_chunks_per_option: int = 3,
    max_evidence_items: int = 20,
) -> tuple[str, dict[str, Any]]:
    """Pack evidence hierarchically with density sorting.

    Output format:
    ```
    === 文档: xxx.pdf (年报) ===
      ## 第四节 管理层讨论
        [E1] 2025年营业收入6023.15亿元...(密度:12.0)
        [E2] 同比增长10.9%...(密度:8.0)
      ## 第十一节 财务报告
        [E3] 资产负债表显示...(密度:6.0)
    === 文档: yyy.pdf ===
      ...
    ```

    Returns (evidence_text, packing_stats).
    """
    # Step 1: Merge redundant adjacent chunks
    merged_chunks = _merge_redundant_chunks(merged_chunks)

    # Step 2: Ensure option coverage — prioritize option-specific chunks
    assigned_ids: set[str] = set()
    priority_chunks: list[dict[str, Any]] = []

    for letter in sorted(options.keys()):
        opt_chunks = evidence_by_option.get(letter, [])
        count = 0
        for chunk in opt_chunks:
            if count >= max_chunks_per_option:
                break
            cid = chunk.get("chunk_id", "")
            if cid in assigned_ids:
                continue
            assigned_ids.add(cid)
            chunk = dict(chunk)
            chunk["_option_label"] = letter
            priority_chunks.append(chunk)
            count += 1

    # Step 3: Fill remaining budget from merged chunks (density-sorted)
    remaining = [c for c in merged_chunks if c.get("chunk_id", "") not in assigned_ids]
    for c in remaining:
        c["_density"] = compute_density(c.get("text", ""))
    remaining.sort(key=lambda c: c.get("_density", 0), reverse=True)

    all_chunks = priority_chunks + remaining

    # Step 4: Assemble hierarchical format
    grouped = _group_by_doc_and_heading(all_chunks)

    char_budget = max_tokens * 2  # ~2 chars per token for Chinese
    evidence_items: list[tuple[int, str, str]] = []  # (eid, text, option_label)
    total_chars = 0
    item_count = 0

    for doc_id, headings in grouped.items():
        # Doc header
        doc_header = f"\n=== 文档: {doc_id} ===\n"
        if total_chars + len(doc_header) <= char_budget:
            total_chars += len(doc_header)

        for heading, h_chunks in headings.items():
            # Sort chunks within heading by density
            for c in h_chunks:
                c["_density"] = c.get("_density", compute_density(c.get("text", "")))
            h_chunks.sort(key=lambda c: c.get("_density", 0), reverse=True)

            heading_added = False
            for chunk in h_chunks:
                if item_count >= max_evidence_items:
                    break
                if total_chars >= char_budget and evidence_items:
                    break

                cid = chunk.get("chunk_id", "")
                if cid in assigned_ids and chunk not in priority_chunks:
                    continue
                assigned_ids.add(cid)

                # Optional section heading marker
                section_prefix = ""
                if not heading_added and heading != "(无章节)":
                    section_prefix = f"  ## {heading}\n"
                    heading_added = True

                eid = len(evidence_items) + 1
                text = chunk.get("text", "")
                opt_label = chunk.get("_option_label", "")

                # Format: [Option X] label if option-specific
                opt_prefix = f"[Option {opt_label}]\n" if opt_label else ""

                density = chunk.get("_density", 0)
                evidence_text = f"{section_prefix}{opt_prefix}[E{eid}] (密度:{density:.0f})\n{text}"

                evidence_items.append((eid, evidence_text, opt_label))
                total_chars += len(evidence_text)
                item_count += 1

    # Step 5: Assemble final text
    lines: list[str] = []
    # Add doc headers in order
    seen_docs: set[str] = set()
    for eid, text, opt_label in evidence_items:
        # Extract doc info from text for headers (simplified)
        lines.append(text)
        lines.append("")

    evidence_text = "\n".join(lines)

    # Step 6: Smart truncation if still over budget
    if total_chars > char_budget:
        evidence_text = _smart_truncate(evidence_text, char_budget)

    # Step 7: Track coverage stats
    covered_options = set()
    for letter in options:
        opt_chunks = evidence_by_option.get(letter, [])
        for chunk in opt_chunks:
            if chunk.get("chunk_id", "") in assigned_ids:
                covered_options.add(letter)
                break

    stats = {
        "num_evidence": len(evidence_items),
        "total_chars": len(evidence_text),
        "covered_options": sorted(covered_options),
        "option_coverage_ratio": len(covered_options) / max(len(options), 1),
        "avg_density": (
            sum(c.get("_density", 0) for c in all_chunks[:len(evidence_items)])
            / max(len(evidence_items), 1)
        ),
    }

    return evidence_text, stats


def _smart_truncate(text: str, char_budget: int) -> str:
    """Intelligently truncate evidence text to fit budget.

    Priority (highest to lowest):
    1. Keep sentences containing numbers
    2. Keep table rows (lines with | separators)
    3. Keep first sentence of each paragraph
    4. Truncate long paragraphs
    """
    if len(text) <= char_budget:
        return text

    import re

    lines = text.split('\n')
    result_lines: list[str] = []
    current_chars = 0

    for line in lines:
        if current_chars + len(line) > char_budget:
            # At budget limit — only add if it's a high-priority line
            has_number = bool(re.search(r'\d', line))
            is_table = '|' in line and '---' not in line
            if has_number or is_table:
                if current_chars + len(line) <= char_budget * 1.1:
                    result_lines.append(line)
                    current_chars += len(line)
            break
        result_lines.append(line)
        current_chars += len(line)

    result = '\n'.join(result_lines)
    if len(result) < len(text):
        result += f"\n\n...(已截断至{char_budget}字符, 原{len(text)}字符)"

    return result


# ============================================================================
# Backward-compatible wrapper
# ============================================================================

def pack_evidence_progressive(
    merged_chunks: list[dict[str, Any]],
    evidence_by_option: dict[str, list[dict[str, Any]]],
    options: dict[str, str],
    max_tokens: int = 6000,
    max_chunks_per_option: int = 3,
) -> tuple[str, dict[str, Any]]:
    """Backward-compatible wrapper for V1's pack_evidence_progressive.

    Now delegates to pack_evidence_hierarchical for V2 features.
    """
    return pack_evidence_hierarchical(
        merged_chunks=merged_chunks,
        evidence_by_option=evidence_by_option,
        options=options,
        max_tokens=max_tokens,
        max_chunks_per_option=max_chunks_per_option,
    )
