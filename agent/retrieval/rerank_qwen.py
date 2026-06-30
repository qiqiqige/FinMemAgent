from __future__ import annotations

"""Optional Qwen-based evidence reranker.

Only invoked when there are >12 top chunks and scores are close.
Used sparingly to stay within token budget.
"""

from typing import Any


def should_rerank(
    chunks: list[dict[str, Any]],
    score_gap_threshold: float = 0.15,
    min_high_score_count: int = 3,
    high_score_threshold: float = 0.5,
) -> bool:
    """Determine if reranking is needed based on score distribution.

    Triggers when:
    1. Top-1 vs top-2 score gap < threshold (ambiguous ranking), OR
    2. Fewer than min_high_score_count chunks have score > high_score_threshold
       (indicates poor overall retrieval quality).

    Args:
        chunks: Retrieved chunks with scores.
        score_gap_threshold: Max gap between top-1 and top-2 to trigger.
        min_high_score_count: Min chunks with high scores expected.
        high_score_threshold: Score threshold for "high quality" chunks.

    Returns:
        True if reranking should be performed.
    """
    if len(chunks) < 2:
        return False

    scores = [c.get("score", c.get("_rrf_score", 0)) for c in chunks]

    # Check 1: Top score gap
    top1, top2 = scores[0], scores[1]
    gap_small = abs(top1 - top2) < score_gap_threshold

    # Check 2: Overall quality
    high_scored = sum(1 for s in scores if s > high_score_threshold)
    quality_low = high_scored < min_high_score_count

    return gap_small or quality_low


def rerank_chunks(
    chunks: list[dict[str, Any]],
    question: str,
    options: dict[str, str],
    qwen_client: Any,
    top_n: int = 8,
) -> list[dict[str, Any]]:
    """Rerank evidence chunks using Qwen for relevance.

    Called when scores are ambiguous (top-1 vs top-2 gap < 0.15)
    or overall retrieval quality is low (< 3 chunks have score > 0.5).

    Returns the top_n most relevant chunks ordered by Qwen's ranking.
    """
    if not qwen_client.available() or len(chunks) <= top_n:
        return chunks

    import json

    # Prepare compressed chunk list for the prompt (show more text for better ranking)
    chunk_list = [
        {"id": f"C{i}", "doc": c.get("doc_id", ""),
         "text": c.get("text", "")[:300],
         "score": c.get("score", c.get("_rrf_score", 0))}
        for i, c in enumerate(chunks[:20])
    ]

    messages = [
        {"role": "system", "content": (
            "你是金融文档检索排序器。基于题目和选项，对候选证据片段排序。"
            "优先选择包含数值、条款编号和实体的片段。"
            "输出JSON: {\"ranked_ids\": [\"C0\", \"C3\", ...]}"
            "只输出JSON，不要Markdown。"
        )},
        {"role": "user", "content": json.dumps({
            "question": question,
            "options": options,
            "candidates": chunk_list,
        }, ensure_ascii=False)},
    ]

    try:
        data = qwen_client.chat_json_for_stage(
            messages, stage="rerank", difficulty="medium",
        )
        ranked = data.get("ranked_ids", [])
        # Reorder chunks based on ranking
        id_to_chunk = {f"C{i}": c for i, c in enumerate(chunks[:20])}
        reranked = []
        seen: set[str] = set()
        for rid in ranked:
            if rid in id_to_chunk and rid not in seen:
                seen.add(rid)
                reranked.append(id_to_chunk[rid])
        # Append any unranked
        for c in chunks:
            if c not in reranked:
                reranked.append(c)
        return reranked[:top_n]
    except Exception:
        return chunks[:top_n]
