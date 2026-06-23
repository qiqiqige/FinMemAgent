from __future__ import annotations

"""Dynamic Summary Extractor — question-aware sentence-level evidence extraction.

Instead of dropping entire chunks that exceed the token budget, this module
extracts the most relevant sentences from each chunk based on question keywords.
This preserves more total information than chunk-level discard.

Industry reference: Sentence-BERT retrieval + extractive summarization in RAG pipelines.
"""

import re
from typing import Any


def summarize_chunk(
    chunk_text: str,
    question_keywords: list[str],
    option_texts: list[str] = None,
    max_sentences: int = 5,
    preserve_tables: bool = True,
) -> str:
    """Extract most relevant sentences from a chunk for a specific question.

    Args:
        chunk_text: The full chunk text.
        question_keywords: Keywords extracted from the question.
        option_texts: Option texts for additional keyword extraction.
        max_sentences: Max sentences to retain (prevents over-truncation).
        preserve_tables: If True, table rows are preserved in full.

    Returns:
        Extracted summary text, or original text if short enough.
    """
    if not chunk_text or not question_keywords:
        return chunk_text

    # Check if this is a table — preserve in full
    if preserve_tables and _is_table(chunk_text):
        return _extract_relevant_table_rows(chunk_text, question_keywords)

    # Split into sentences (Chinese sentence boundaries)
    sentences = _split_sentences(chunk_text)
    if len(sentences) <= max_sentences:
        return chunk_text

    # Score each sentence by keyword overlap
    scored = []
    for i, sent in enumerate(sentences):
        score = _relevance_score(sent, question_keywords, option_texts or [])
        # Bonus for structural boundaries (clause markers, headings)
        if _is_structural_boundary(sent):
            score += 0.2
        # Bonus for numeric content (financial data)
        if re.search(r'\d+\.?\d*\s*(?:亿|万|%|元|个百分点)', sent):
            score += 0.3
        scored.append((i, score, sent))

    # Sort by score descending, take top max_sentences
    scored.sort(key=lambda x: x[1], reverse=True)
    top_indices = sorted([s[0] for s in scored[:max_sentences]])

    # Reconstruct in original order
    result = '\n'.join(sentences[i] for i in top_indices)

    # If we lost too much, fall back to first-N
    if len(result) < len(chunk_text) * 0.2 and len(chunk_text) > 200:
        return '\n'.join(sentences[:max_sentences])

    return result


def summarize_chunks_batch(
    chunks: list[dict[str, Any]],
    question_keywords: list[str],
    option_texts: list[str] = None,
    max_sentences_per_chunk: int = 5,
) -> list[dict[str, Any]]:
    """Apply dynamic summarization to multiple chunks.

    Returns new chunk dicts with summarized text. Chunks with no relevant
    sentences get their text reduced but never fully removed.
    """
    summarized = []
    for chunk in chunks:
        new_chunk = dict(chunk)
        original_text = chunk.get("text", "")

        # Skip very short chunks
        if len(original_text) < 100:
            summarized.append(new_chunk)
            continue

        new_text = summarize_chunk(
            original_text,
            question_keywords,
            option_texts,
            max_sentences=max_sentences_per_chunk,
        )
        new_chunk["text"] = new_text
        new_chunk["_summarized"] = len(new_text) < len(original_text)
        new_chunk["_original_length"] = len(original_text)
        summarized.append(new_chunk)

    return summarized


def _split_sentences(text: str) -> list[str]:
    """Split Chinese text into sentences on common delimiters."""
    # Split on Chinese sentence-ending punctuation, preserving delimiters
    parts = re.split(r'(?<=[。！？；\n])', text)

    # Split on English .!? followed by whitespace and capital/CJK char
    # Using manual iteration to avoid variable-width look-behind (not supported by re)
    result: list[str] = []
    for part in parts:
        start = 0
        for m in re.finditer(r'[.!?]\s+', part):
            end = m.end()
            if end < len(part) and re.match(r'[A-Z一-鿿]', part[end]):
                result.append(part[start:end])
                start = end
        result.append(part[start:])
    return [p.strip() for p in result if p.strip()]


def _is_table(text: str) -> bool:
    """Detect if text contains a markdown table."""
    lines = text.strip().split('\n')
    pipe_lines = sum(1 for l in lines if '|' in l)
    return pipe_lines >= 2 and pipe_lines >= len(lines) * 0.5


def _extract_relevant_table_rows(text: str, keywords: list[str]) -> str:
    """Extract table rows matching question keywords."""
    lines = text.split('\n')
    if len(lines) <= 6:
        return text  # Small table, keep all

    header = lines[:2]  # Always keep header + separator
    body = lines[2:]
    relevant = []
    for line in body:
        if any(kw in line for kw in keywords):
            relevant.append(line)

    if not relevant:
        # No keyword matches — keep header and first 3 data rows
        return '\n'.join(header + body[:3])

    return '\n'.join(header + relevant)


def _relevance_score(
    sentence: str,
    question_keywords: list[str],
    option_texts: list[str],
) -> float:
    """Score sentence relevance to the question.

    Uses keyword overlap with decay for long sentences (density matters).
    """
    score = 0.0
    for kw in question_keywords:
        if len(kw) >= 2 and kw in sentence:
            score += 1.0
    for opt_text in option_texts or []:
        # Check for significant option keywords (>2 chars)
        for word in re.findall(r'[一-鿿]{2,}', opt_text):
            if word in sentence:
                score += 0.5
    # Normalize by sentence length (favor dense sentences)
    if len(sentence) > 0:
        score = score * min(1.0, 100.0 / len(sentence))
    return score


def _is_structural_boundary(text: str) -> bool:
    """Detect structural boundary markers in Chinese text."""
    patterns = [
        r'第[一二三四五六七八九十\d]+[节条款章]',
        r'[\(（][一二三四五六七八九十\d]+[\)）]',
        r'^[#]+\s',
        r'^(?:根据|依照|按照|关于)',
    ]
    return any(re.match(p, text.strip()) for p in patterns)
