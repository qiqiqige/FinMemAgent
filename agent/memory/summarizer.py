from __future__ import annotations

"""Progressive Summarizer — dynamic multi-granularity summarization.

Three tiers:
- Tier 1: Doc-level summary (200 chars, generated at index time)
- Tier 2: Chunk-level summary (1 sentence, generated on first retrieval)
- Tier 3: Session consolidation (every N questions on same doc)
"""

from typing import Any

# In-memory cache for chunk summaries (avoids re-summarizing same chunk)
_chunk_summary_cache: dict[str, str] = {}


def summarize_chunk(
    chunk_text: str,
    chunk_id: str,
    qwen_client: Any | None = None,
) -> str:
    """Generate a 1-sentence summary for a chunk.

    Uses Qwen if available, otherwise extracts first sentence.

    Args:
        chunk_text: The full text of the chunk.
        chunk_id: Unique chunk identifier (for caching).
        qwen_client: Optional Qwen client for better summaries.

    Returns:
        A single-sentence summary of the chunk.
    """
    # Check cache first
    if chunk_id in _chunk_summary_cache:
        return _chunk_summary_cache[chunk_id]

    if qwen_client and qwen_client.available():
        summary = _qwen_summarize_chunk(chunk_text, qwen_client)
    else:
        summary = _rule_summarize_chunk(chunk_text)

    _chunk_summary_cache[chunk_id] = summary
    return summary


def _qwen_summarize_chunk(text: str, qwen_client: Any) -> str:
    """Use Qwen to generate a one-sentence summary."""
    import json

    messages = [
        {"role": "system", "content": (
            "你是金融文本摘要器。用一句话（不超过100字）概括以下文本的核心信息。"
            "保留数值、公司名、条款编号。只输出摘要文本，不要JSON格式。"
        )},
        {"role": "user", "content": text[:2000]},  # Truncate if very long
    ]

    try:
        result = qwen_client.chat_for_stage(
            messages, stage="doc_summary", difficulty="medium",
        )
        summary = result.get("content", "").strip()
        if summary and len(summary) > 10:
            return summary[:200]  # Cap at 200 chars
    except Exception:
        pass

    return _rule_summarize_chunk(text)


def _rule_summarize_chunk(text: str) -> str:
    """Fallback: extract first meaningful sentence as summary."""
    import re

    # Split on sentence boundaries
    sentences = re.split(r"[。；\n]", text)
    for s in sentences:
        s = s.strip()
        if len(s) >= 15:  # Skip very short fragments
            return s[:200]
    return text[:200]


def consolidate_chunk_summaries(
    summaries: list[str],
    doc_id: str,
    qwen_client: Any | None = None,
) -> str:
    """Consolidate multiple chunk summaries into a document-level knowledge snippet.

    Args:
        summaries: List of chunk summary strings.
        doc_id: Document identifier.
        qwen_client: Optional Qwen client.

    Returns:
        A consolidated knowledge paragraph.
    """
    if not summaries:
        return ""

    if len(summaries) <= 2:
        return " | ".join(summaries)

    if qwen_client and qwen_client.available():
        return _qwen_consolidate_summaries(summaries, doc_id, qwen_client)

    # Rule-based: just concatenate with separators
    return "【文档知识】" + " | ".join(summaries[:8])


def _qwen_consolidate_summaries(
    summaries: list[str],
    doc_id: str,
    qwen_client: Any,
) -> str:
    """Use Qwen to consolidate multiple summaries."""
    import json

    messages = [
        {"role": "system", "content": (
            "你是金融知识整合器。将多条证据摘要整合为一段连贯的知识描述。"
            "保留所有数值和关键实体。输出纯文本，不超过300字。"
        )},
        {"role": "user", "content": json.dumps({
            "doc_id": doc_id,
            "summaries": summaries[:15],  # Limit to 15
        }, ensure_ascii=False)},
    ]

    try:
        result = qwen_client.chat_for_stage(
            messages, stage="consolidate", difficulty="medium",
        )
        text = result.get("content", "").strip()
        if text and len(text) > 20:
            return text[:500]
    except Exception:
        pass

    return " | ".join(summaries[:8])


def clear_summary_cache() -> None:
    """Clear the chunk summary cache."""
    _chunk_summary_cache.clear()


def get_cached_summary(chunk_id: str) -> str | None:
    """Get a cached chunk summary, or None if not cached."""
    return _chunk_summary_cache.get(chunk_id)
