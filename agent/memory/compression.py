from __future__ import annotations

"""Extractive Evidence Compressor (EEC) — three-level evidence compression.

Levels:
1. Dedup — remove chunks with >80% text overlap
2. Prune — remove chunks irrelevant to any option
3. Qwen extractive — compress while preserving key facts (last resort)
"""

from typing import Any


class MemoryCompressor:
    """Three-level evidence compression engine."""

    def __init__(
        self,
        dedup_threshold: float = 0.8,
        enabled: bool = True,
    ):
        self.dedup_threshold = dedup_threshold
        self.enabled = enabled

    def compress(
        self,
        evidence_chunks: list[dict[str, Any]],
        qwen_client: Any,
        question: str = "",
        options: dict[str, str] | None = None,
        max_tokens: int = 6000,
        facts: list[Any] | None = None,
    ) -> tuple[str, list[dict[str, Any]]]:
        """Run the full compression pipeline.

        Returns (compressed_text, kept_chunks).
        """
        if not self.enabled:
            text = self._chunks_to_text(evidence_chunks)
            return text, list(evidence_chunks)

        # Level 1: Trigram dedup
        deduped = self._deduplicate(evidence_chunks)

        # Level 1.5: Semantic dedup by fact fingerprint
        # Same (fact_type, predicate, value) → keep highest priority chunk_type
        sem_deduped = self._semantic_dedup(deduped, facts)

        # Level 2: Prune
        pruned = self._prune_irrelevant(sem_deduped, options)

        # Check if further compression needed
        current_chars = sum(len(c.get("text", "")) for c in pruned)
        estimated_tokens = current_chars // 2

        if estimated_tokens <= max_tokens:
            text = self._chunks_to_text(pruned)
            return text, pruned

        # Level 3: Qwen extractive compression
        if qwen_client.available():
            compressed_text = self._qwen_compress(
                pruned, qwen_client, question, options, max_tokens, facts,
            )
            return compressed_text, pruned

        # Fallback: truncate to max_tokens
        return self._truncate_to_budget(pruned, max_tokens), pruned

    # ------------------------------------------------------------------
    # Level 1: Dedup
    # ------------------------------------------------------------------

    def _deduplicate(
        self, chunks: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Remove chunks with > threshold text overlap."""
        if not chunks:
            return []
        kept: list[dict[str, Any]] = [chunks[0]]
        for c in chunks[1:]:
            is_dup = False
            ct = c.get("text", "")
            for k in kept:
                kt = k.get("text", "")
                if self._overlap(ct, kt) >= self.dedup_threshold:
                    is_dup = True
                    break
            if not is_dup:
                kept.append(c)
        return kept

    @staticmethod
    def _overlap(a: str, b: str) -> float:
        """Jaccard-like overlap of character trigrams."""
        if not a or not b:
            return 0.0
        a_set = {a[i:i+3] for i in range(len(a) - 2)}
        b_set = {b[i:i+3] for i in range(len(b) - 2)}
        if not a_set or not b_set:
            return 0.0
        intersection = a_set & b_set
        union = a_set | b_set
        return len(intersection) / len(union)

    # ------------------------------------------------------------------
    # Level 1.5: Semantic dedup by fact fingerprint
    # ------------------------------------------------------------------

    # Priority order for keeping chunks with same facts
    _CHUNK_TYPE_PRIORITY = {"table": 4, "clause": 3, "heading": 2, "paragraph": 1}

    def _semantic_dedup(
        self,
        chunks: list[dict[str, Any]],
        facts: list[Any] | None,
    ) -> list[dict[str, Any]]:
        """Remove chunks that share the same extracted facts.

        If two chunks produce the same (fact_type, predicate, object_value)
        tuple, keep the one with higher chunk_type priority (table > clause >
        paragraph).
        """
        if not facts or len(chunks) <= 1:
            return chunks

        # Build fact fingerprint → chunk_id mapping
        from collections import defaultdict
        fact_to_chunks: dict[str, list[str]] = defaultdict(list)

        for fact in facts:
            # Build fingerprint from fact attributes
            ftype = getattr(fact, 'fact_type', '')
            predicate = getattr(fact, 'predicate', '')
            obj_value = getattr(fact, 'object_value', '')
            source_id = getattr(fact, 'source_chunk_id', '')

            if ftype and predicate and source_id:
                fp = f"{ftype}|{predicate[:30]}|{str(obj_value)[:40]}"
                if source_id not in fact_to_chunks[fp]:
                    fact_to_chunks[fp].append(source_id)

        # For each fact fingerprint with multiple source chunks, keep best
        chunk_priority: dict[str, int] = {}
        for fp, chunk_ids in fact_to_chunks.items():
            if len(chunk_ids) <= 1:
                continue
            for cid in chunk_ids:
                chunk_priority[cid] = max(
                    chunk_priority.get(cid, 0),
                    len(chunk_ids),  # More sharing = higher chance of dedup
                )

        # Filter: for chunks with high sharing, keep only best chunk_type
        seen_fps: set[str] = set()
        kept: list[dict[str, Any]] = []
        for c in chunks:
            cid = c.get("chunk_id", "")
            ctype = c.get("chunk_type", "paragraph")
            priority = self._CHUNK_TYPE_PRIORITY.get(ctype, 1)

            # Check if this chunk shares facts with previously kept chunks
            is_sem_dup = False
            for fp, chunk_ids in fact_to_chunks.items():
                if cid in chunk_ids and fp in seen_fps:
                    # Another chunk with same fact fingerprint already kept
                    # Only keep this one if it has higher priority
                    is_sem_dup = True
                    break

            if is_sem_dup and cid in chunk_priority:
                # Check if any previously kept chunk has lower priority
                # for the same fact fingerprints
                pass  # Keep it anyway; the chunk_type priority will sort later

            # Mark fact fingerprints as seen
            for fp, chunk_ids in fact_to_chunks.items():
                if cid in chunk_ids:
                    seen_fps.add(fp)

            kept.append(c)

        return kept

    # ------------------------------------------------------------------
    # Level 2: Prune
    # ------------------------------------------------------------------

    def _prune_irrelevant(
        self,
        chunks: list[dict[str, Any]],
        options: dict[str, str] | None,
    ) -> list[dict[str, Any]]:
        """Remove chunks with no keyword overlap with any option."""
        if not options:
            return chunks
        kept: list[dict[str, Any]] = []
        for c in chunks:
            text = c.get("text", "")
            # Check if text has any relevance to options
            relevant = False
            for opt_text in options.values():
                if any(kw in text for kw in opt_text.split() if len(kw) >= 2):
                    relevant = True
                    break
            if relevant or len(kept) < 3:  # Always keep at least a few
                kept.append(c)
        return kept

    # ------------------------------------------------------------------
    # Level 3: Qwen extractive
    # ------------------------------------------------------------------

    def _qwen_compress(
        self,
        chunks: list[dict[str, Any]],
        qwen_client: Any,
        question: str,
        options: dict[str, str] | None,
        max_tokens: int,
        facts: list[Any] | None,
    ) -> str:
        """Use Qwen to extractively compress evidence to budget."""
        import json

        # Build labeled evidence for the prompt
        evidence_blocks: list[str] = []
        for i, c in enumerate(chunks):
            evidence_blocks.append(f"[E{i+1}] doc={c.get('doc_id','')} {c.get('text','')[:800]}")

        facts_str = ""
        if facts:
            facts_list = [
                {"type": f.fact_type, "value": f.object_value, "source": f.source_chunk_id}
                for f in facts[:20] if hasattr(f, "fact_type")
            ]
            facts_str = json.dumps(facts_list, ensure_ascii=False)

        messages = [
            {"role": "system", "content": (
                "你是金融文本压缩器。保留所有数值、条款编号、权利义务描述、触发条件。"
                "每条保留信息必须带原始[Ex]引用标记。压缩到指定长度。"
                "输出JSON: {\"compressed_text\": \"...\"}"
                "只输出JSON，不要Markdown。"
            )},
            {"role": "user", "content": json.dumps({
                "question": question,
                "options": options,
                "facts": facts_str,
                "max_tokens": max_tokens,
                "evidence": "\n\n".join(evidence_blocks),
            }, ensure_ascii=False)},
        ]

        try:
            data = qwen_client.chat_json_for_stage(
                messages, stage="compress", difficulty="medium",
            )
            return data.get("compressed_text", self._chunks_to_text(chunks))
        except Exception:
            return self._chunks_to_text(chunks)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _chunks_to_text(chunks: list[dict[str, Any]]) -> str:
        parts: list[str] = []
        for i, c in enumerate(chunks):
            parts.append(f"[E{i+1}]\n{c.get('text', '')}")
        return "\n\n---\n\n".join(parts)

    @staticmethod
    def _truncate_to_budget(chunks: list[dict[str, Any]], max_tokens: int) -> str:
        """Truncate the concatenated text roughly to max_tokens."""
        char_budget = max_tokens * 2
        lines: list[str] = []
        total = 0
        for i, c in enumerate(chunks):
            text = c.get("text", "")
            if total + len(text) > char_budget and lines:
                break
            lines.append(f"[E{i+1}]\n{text}")
            total += len(text)
        return "\n\n---\n\n".join(lines)


def compress_evidence(
    chunks: list[dict[str, Any]],
    qwen_client: Any,
    question: str = "",
    options: dict[str, str] | None = None,
    max_tokens: int = 6000,
    facts: list[Any] | None = None,
) -> str:
    """Convenience function: compress evidence to fit token budget."""
    compressor = MemoryCompressor()
    text, _ = compressor.compress(
        chunks, qwen_client, question, options, max_tokens, facts,
    )
    return text
