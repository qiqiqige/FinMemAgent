"""Chunk上下文扩展模块 — 为检索到的证据chunk补全相邻内容，提供更完整的上下文。

BM25检索返回的是孤立chunk，但关键证据（表格与表头、连续条款、跨chunk拆分的段落）
往往跨越相邻chunk。本模块拉取相邻chunk以提供更完整的上下文，纯确定性逻辑。
"""

from __future__ import annotations

from agent.schemas import RetrievalResult


def _get_neighbor_chunk_ids(
    chunk_id: str,
    index,
    max_neighbors: int = 2,
    same_section_only: bool = True,
) -> list[str]:
    """Get neighbor chunk IDs adjacent to the given chunk.

    Looks at doc_chunk_pos to find chunks immediately before/after
    in the same document, then filters by section if requested.
    """
    if chunk_id not in index.doc_chunk_pos:
        return []

    pos = index.doc_chunk_pos[chunk_id]
    chunk = index.chunk_by_id.get(chunk_id)
    if chunk is None:
        return []

    doc_id = chunk.doc_id
    doc_chunks = index.doc_chunks_ordered.get(doc_id, [])
    current_section = _normalize_section_key(chunk)

    neighbors: list[str] = []
    # 向后查找相邻chunk
    for offset in range(1, max_neighbors + 1):
        prev_pos = pos - offset
        if prev_pos < 0:
            break
        prev_chunk = doc_chunks[prev_pos]
        if same_section_only and current_section:
            prev_section = _normalize_section_key(prev_chunk)
            if prev_section and prev_section != current_section:
                break
        neighbors.append(prev_chunk.chunk_id)

    # 向前查找相邻chunk
    for offset in range(1, max_neighbors + 1):
        next_pos = pos + offset
        if next_pos >= len(doc_chunks):
            break
        next_chunk = doc_chunks[next_pos]
        if same_section_only and current_section:
            next_section = _normalize_section_key(next_chunk)
            if next_section and next_section != current_section:
                break
        neighbors.append(next_chunk.chunk_id)

    return neighbors[:max_neighbors]


def _normalize_section_key(chunk) -> str:
    """Extract a normalized section key from chunk metadata."""
    section = ""
    if hasattr(chunk, 'section') and chunk.section:
        section = str(chunk.section).strip()
    elif hasattr(chunk, 'metadata') and chunk.metadata:
        section = str(chunk.metadata.get("section", "")).strip()
    # 归一化：压缩空格、小写化以便比较
    return " ".join(section.split()).lower()


def expand_chunk_context(
    chunk: RetrievalResult,
    index,
    max_neighbors: int = 2,
    same_section_only: bool = True,
) -> list[RetrievalResult]:
    """Expand a single evidence chunk with its document neighbors.

    Args:
        chunk: The original retrieval result.
        index: BM25SearchIndex with doc_chunk_pos and doc_chunks_ordered.
        max_neighbors: Max neighbor chunks to include (total, not per side).
        same_section_only: If True, only include neighbors in the same section.

    Returns:
        List starting with the original chunk, followed by neighbor chunks.
    """
    results = [chunk]
    neighbor_ids = _get_neighbor_chunk_ids(
        chunk.chunk_id, index, max_neighbors=max_neighbors,
        same_section_only=same_section_only,
    )
    for nid in neighbor_ids:
        neighbor_chunk = index.chunk_by_id.get(nid)
        if neighbor_chunk is None:
            continue
        results.append(RetrievalResult(
            chunk_id=neighbor_chunk.chunk_id,
            doc_id=neighbor_chunk.doc_id,
            domain=neighbor_chunk.domain,
            score=chunk.score * 0.5,  # 相邻chunk分数为锚点的一半
            source=f"{chunk.source}_neighbor",
            query=chunk.query,
            evidence_text=neighbor_chunk.text,
            metadata={
                **(neighbor_chunk.metadata or {}),
                "is_neighbor": True,
                "anchor_chunk_id": chunk.chunk_id,
            },
        ))
    return results


def expand_evidence_batch(
    evidence: list[RetrievalResult],
    index,
    max_total: int = 8,
    max_neighbors_per_chunk: int = 1,
) -> list[RetrievalResult]:
    """Expand a batch of evidence chunks with context, capped at max_total.

    Expands the top-3 highest-scoring chunks (1 neighbor each), then
    deduplicates by chunk_id. Total output never exceeds max_total.

    Args:
        evidence: Original evidence list from retrieval.
        index: BM25SearchIndex instance.
        max_total: Maximum total evidence items after expansion.
        max_neighbors_per_chunk: Max neighbors to add per anchor chunk.

    Returns:
        Expanded and deduplicated evidence list, capped at max_total.
    """
    if not evidence or max_neighbors_per_chunk <= 0:
        return evidence[:max_total]

    # 按分数降序排列
    sorted_ev = sorted(evidence, key=lambda e: e.score, reverse=True)

    seen_ids: set[str] = set()
    expanded: list[RetrievalResult] = []

    # 扩展前3个得分最高的chunk
    expand_count = min(3, len(sorted_ev))
    for i in range(expand_count):
        chunk = sorted_ev[i]
        if chunk.chunk_id in seen_ids:
            continue

        chunk_group = expand_chunk_context(
            chunk, index,
            max_neighbors=max_neighbors_per_chunk,
            same_section_only=True,
        )
        for item in chunk_group:
            if item.chunk_id not in seen_ids:
                seen_ids.add(item.chunk_id)
                expanded.append(item)
                if len(expanded) >= max_total:
                    return expanded

    # 追加剩余未扩展chunk，不超过max_total
    for chunk in sorted_ev:
        if chunk.chunk_id not in seen_ids:
            seen_ids.add(chunk.chunk_id)
            expanded.append(chunk)
            if len(expanded) >= max_total:
                break

    return expanded[:max_total]
