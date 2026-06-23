from __future__ import annotations

"""Qwen-based pointwise relevance reranker for retrieval.

Uses qwen3.6-flash to score chunk relevance against a question and its
options. Batches chunks for efficient scoring. Falls back to keyword-based
scoring when the API is unavailable.

Key design choices:
- Uses flash model (cheaper, faster) rather than plus for scoring
- Batch size of 10 chunks per API call
- Numeric density bonus applied to final scores
- Coverage tracking per option
"""

import re
from typing import Any


def rerank_with_qwen(
    question: str,
    options: dict[str, str],
    chunks: list[dict[str, Any]],
    qwen_client: Any,
    batch_size: int = 10,
    top_k: int = 12,
) -> dict[str, Any]:
    """Rerank candidate chunks using Qwen relevance scoring.

    This is the main entry point for the two-stage retrieval's Phase 2.

    Args:
        question: The question text.
        options: Dict of option letters to option texts.
        chunks: Candidate chunks from BM25 broad recall.
        qwen_client: QwenClient instance for scoring.
        batch_size: Chunks per scoring API call.
        top_k: Number of top chunks to return after reranking.

    Returns:
        {
            "ranked": list of chunks with _relevance_score, sorted desc,
            "coverage": {option_letter: [chunk_ids]} coverage per option,
            "stats": {num_scored, avg_score, num_api_calls}
        }
    """
    if not chunks:
        return {"ranked": [], "coverage": {}, "stats": {"num_scored": 0, "avg_score": 0, "num_api_calls": 0}}

    # Phase 2a: Pre-filter — remove obviously irrelevant chunks
    filtered = _pre_filter(chunks, question, options)
    if len(filtered) > 50:
        # Limit candidate pool size for cost control
        filtered = _rule_score_and_truncate(filtered, question, options, max_candidates=50)

    # Phase 2b: Qwen relevance scoring
    if qwen_client and qwen_client.available():
        scored = qwen_client.batch_score(question, options, filtered, batch_size=batch_size)
    else:
        scored = _keyword_fallback_score_full(question, options, filtered)

    # Phase 2c: Coverage-aware selection
    ranked, coverage = _coverage_aware_select(scored, options, top_k=top_k)

    # Stats
    scores = [c.get("_relevance_score", 0) for c in ranked]
    avg_score = sum(scores) / max(len(scores), 1)
    num_api_calls = (len(filtered) + batch_size - 1) // batch_size if qwen_client and qwen_client.available() else 0

    return {
        "ranked": ranked,
        "coverage": coverage,
        "stats": {
            "num_scored": len(scored),
            "avg_score": round(avg_score, 2),
            "num_api_calls": num_api_calls,
        },
    }


def _pre_filter(
    chunks: list[dict[str, Any]],
    question: str,
    options: dict[str, str],
) -> list[dict[str, Any]]:
    """Remove chunks with zero keyword overlap against any option.

    This is a fast rule-based filter before the more expensive Qwen scoring.
    """
    # Build keyword sets from question and each option
    all_text = question + " " + " ".join(options.values())
    keywords = _extract_keywords(all_text, min_len=2)

    if not keywords:
        return list(chunks)

    filtered = []
    for chunk in chunks:
        text = chunk.get("text", "")
        if not text:
            continue
        # At least 2 keyword hits needed
        hits = sum(1 for kw in keywords if kw in text)
        if hits >= 2:
            filtered.append(chunk)
        elif _has_number_match(text, all_text):
            # Keep if it has matching numbers
            filtered.append(chunk)

    # If too aggressive, return original
    if len(filtered) < 5:
        return list(chunks)

    return filtered


def _rule_score_and_truncate(
    chunks: list[dict[str, Any]],
    question: str,
    options: dict[str, str],
    max_candidates: int = 50,
) -> list[dict[str, Any]]:
    """Score and truncate candidate pool by rule-based relevance."""
    scored = _keyword_fallback_score_full(question, options, chunks)
    return scored[:max_candidates]


def _coverage_aware_select(
    scored_chunks: list[dict[str, Any]],
    options: dict[str, str],
    top_k: int = 12,
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """Select top chunks ensuring each option has adequate coverage.

    Strategy:
    1. Select top-2 chunks per option (coverage floor)
    2. Fill remaining slots with highest-scoring chunks
    3. Deduplicate by chunk_id
    """
    selected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    coverage: dict[str, list[str]] = {k: [] for k in options}

    # Round 1: Coverage floor — best 2 chunks per option
    per_option_pool: dict[str, list[dict[str, Any]]] = {k: [] for k in options}
    for chunk in scored_chunks:
        text = chunk.get("text", "")
        chunk_id = chunk.get("chunk_id", "")
        for opt_letter, opt_text in options.items():
            if _option_text_overlap(text, opt_text) >= 0.3:
                per_option_pool[opt_letter].append(chunk)
                # No break — chunk can be relevant to multiple options

    for opt_letter, opt_chunks in per_option_pool.items():
        # Sort by relevance score, dedup within option
        opt_chunks.sort(key=lambda c: c.get("_relevance_score", 0), reverse=True)
        opt_seen: set[str] = set()
        for chunk in opt_chunks[:2]:
            cid = chunk.get("chunk_id", "")
            if cid not in seen_ids and cid not in opt_seen:
                seen_ids.add(cid)
                opt_seen.add(cid)
                selected.append(chunk)
                coverage[opt_letter].append(cid)

    # Round 2: Fill remaining slots with highest-scoring chunks
    for chunk in scored_chunks:
        if len(selected) >= top_k:
            break
        cid = chunk.get("chunk_id", "")
        if cid not in seen_ids:
            seen_ids.add(cid)
            selected.append(chunk)
            # Track coverage — chunk can match multiple options
            text = chunk.get("text", "")
            for opt_letter, opt_text in options.items():
                if _option_text_overlap(text, opt_text) >= 0.3:
                    coverage[opt_letter].append(cid)
                    # No break — track for all matching options

    return selected, coverage


def _option_text_overlap(chunk_text: str, option_text: str) -> float:
    """Compute keyword overlap ratio between chunk and option text."""
    if not chunk_text or not option_text:
        return 0.0
    opt_keywords = _extract_keywords(option_text, min_len=2)
    if not opt_keywords:
        return 0.0
    hits = sum(1 for kw in opt_keywords if kw in chunk_text)
    return hits / len(opt_keywords)


def _has_number_match(text: str, reference: str) -> bool:
    """Check if text shares any numeric values with reference."""
    nums_text = set(re.findall(r'\d+\.?\d*', text))
    nums_ref = set(re.findall(r'\d+\.?\d*', reference))
    return bool(nums_text & nums_ref)


def _extract_keywords(text: str, min_len: int = 2) -> set[str]:
    """Extract meaningful Chinese keyword bigrams/trigrams."""
    keywords: set[str] = set()
    # Chinese characters and digit sequences
    cleaned = re.sub(r'[^一-鿿\d%]', '', text)
    for word_len in (2, 3, 4):
        for i in range(len(cleaned) - word_len + 1):
            kw = cleaned[i:i + word_len]
            if len(kw) >= min_len:
                keywords.add(kw)
    # Also add numeric patterns
    for match in re.finditer(r'\d+\.?\d*\s*(?:亿|万|千|百)?\s*(?:元|%|年|月|日|人)?', text):
        keywords.add(match.group())
    return keywords


def _keyword_fallback_score_full(
    question: str,
    options: dict[str, str],
    chunks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Full keyword-based fallback scoring."""
    from agent.qwen_client import _simple_keyword_score

    scored = []
    for chunk in chunks:
        c = dict(chunk)
        c["_relevance_score"] = _simple_keyword_score(question, options, c)
        scored.append(c)

    scored.sort(key=lambda c: c.get("_relevance_score", 0), reverse=True)
    return scored
