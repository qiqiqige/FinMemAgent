from __future__ import annotations

"""Session Consolidation — L5 of the five-layer memory system.

Accumulates knowledge across questions on the same document, enabling
cross-question learning. After every N questions on a document,
consolidated knowledge is injected into the evidence context.

This helps with: "I've already answered 3 questions about this insurance
contract, here's what I know so far..."

Thread-safe: public mutating methods are guarded by ``threading.Lock``.
"""

import threading
from typing import Any


class SessionConsolidation:
    """Cross-question knowledge consolidation for documents.

    Tracks what has been learned about each document across multiple
    questions and consolidates into concise knowledge snippets.
    """

    def __init__(self, interval: int = 3, max_tokens: int = 500):
        self._interval = interval
        self._max_tokens = max_tokens

        # doc_id → list of learned facts
        self._doc_knowledge: dict[str, list[str]] = {}

        # doc_id → question count
        self._question_counts: dict[str, int] = {}

        # doc_id → consolidated summary text
        self._consolidated: dict[str, str] = {}

        self._lock = threading.Lock()

    def add_result(
        self,
        doc_ids: list[str],
        question: str,
        answer: str,
        learned_summary: str = "",
    ) -> None:
        """Record the result of answering a question about these documents.

        Thread-safe.
        """
        with self._lock:
            for doc_id in doc_ids:
                if doc_id not in self._doc_knowledge:
                    self._doc_knowledge[doc_id] = []
                    self._question_counts[doc_id] = 0

                self._question_counts[doc_id] += 1

                if learned_summary:
                    self._doc_knowledge[doc_id].append(learned_summary)

    def should_consolidate(self, doc_id: str) -> bool:
        """Check if it's time to consolidate knowledge for a document.

        Thread-safe.
        """
        with self._lock:
            count = self._question_counts.get(doc_id, 0)
            return count > 0 and count % self._interval == 0

    # Document summaries cache (populated externally from progressive_index)
    _doc_summaries: dict[str, str] = {}

    @classmethod
    def set_doc_summaries(cls, summaries: dict[str, str]) -> None:
        """Set document summaries from progressive_index for first-question injection."""
        cls._doc_summaries = summaries

    def get_accumulated_knowledge(
        self,
        doc_ids: list[str],
        max_tokens: int | None = None,
    ) -> str:
        """Get accumulated knowledge for a set of documents.

        For documents with NO prior questions, injects the document summary
        (from progressive_index) as initial context. For documents with
        accumulated knowledge, returns consolidated facts.

        Returns a string suitable for injecting into the evidence context.

        Args:
            doc_ids: Document IDs to get knowledge for.
            max_tokens: Max tokens for the knowledge text (default: self._max_tokens).

        Returns:
            Knowledge string, or "" if nothing accumulated.
        """
        max_t = max_tokens or self._max_tokens
        parts: list[str] = []

        for doc_id in doc_ids:
            count = self._question_counts.get(doc_id, 0)
            if count == 0:
                # First question on this document — inject document summary
                summary = self._doc_summaries.get(doc_id, "")
                if summary:
                    parts.append(f"📋 {doc_id} 文档概要: {summary}")
            else:
                knowledge = self._get_for_doc(doc_id)
                if knowledge:
                    parts.append(f"📋 {doc_id}: " + "; ".join(knowledge[:5]))

        if not parts:
            return ""

        text = "【文档背景知识】\n" + "\n".join(parts)

        # Rough truncation: 2 chars ≈ 1 token
        max_chars = max_t * 2
        if len(text) > max_chars:
            text = text[:max_chars] + "\n...(已截断)"

        return text

    # Cross-document fact index for linking
    _cross_doc_index: dict[str, list[tuple[str, str, str]]] = {}
    # metric_name → [(doc_id, value_str, question_context)]

    def link_cross_doc_facts(self) -> dict[str, list[str]]:
        """Link facts across documents by shared metrics.

        Finds facts from different docs that share the same metric/entity
        and creates cross-references for comparison questions.

        Returns: {metric_name: [comparison_strings]}
        """
        from collections import defaultdict
        metric_docs: dict[str, list[tuple[str, str]]] = defaultdict(list)

        for doc_id, facts in self._doc_knowledge.items():
            for fact in facts:
                # Extract potential metric names (entity-like patterns)
                for word in fact.split(';'):
                    word = word.strip()
                    if not word:
                        continue
                    # Extract metric keyword (first 2-4 chars before number)
                    import re
                    m = re.match(r'(.{2,10}?)(\d+\.?\d*)', word)
                    if m:
                        metric = m.group(1).strip()
                        value = m.group(2)
                        metric_docs[metric].append((doc_id, value))

        links: dict[str, list[str]] = {}
        for metric, entries in metric_docs.items():
            if len(entries) >= 2:
                # At least 2 different docs share this metric
                comparisons = []
                for doc_id, value in entries:
                    comparisons.append(f"{doc_id}: {metric}{value}")
                links[metric] = comparisons

        return links

    def consolidate(
        self,
        doc_id: str,
        qwen_client: Any | None = None,
    ) -> str:
        """Consolidate accumulated knowledge for a document.

        Thread-safe: acquires lock so only one thread consolidates a given doc.
        """
        with self._lock:
            facts = self._doc_knowledge.get(doc_id, [])
            if not facts:
                return ""

            if qwen_client and qwen_client.available() and len(facts) >= 3:
                consolidated = self._qwen_consolidate(facts, doc_id, qwen_client)
            else:
                consolidated = "; ".join(facts[-10:])  # Last 10 facts

            self._consolidated[doc_id] = consolidated
            return consolidated

    def _qwen_consolidate(
        self,
        facts: list[str],
        doc_id: str,
        qwen_client: Any,
    ) -> str:
        """Use Qwen to produce a concise consolidation of accumulated facts."""
        import json

        messages = [
            {"role": "system", "content": (
                "你是知识整合器。将多条关于同一文档的事实整合为一段简洁的知识摘要。"
                "保留所有数值和关键实体。输出纯文本，不超过200字。"
            )},
            {"role": "user", "content": json.dumps({
                "doc_id": doc_id,
                "accumulated_facts": facts,
            }, ensure_ascii=False)},
        ]

        try:
            data = qwen_client.chat_json_for_stage(
                messages, stage="consolidate", difficulty="medium",
            )
            return data.get("content", "; ".join(facts[-5:]))
        except Exception:
            return "; ".join(facts[-5:])  # Fallback: last 5 facts

    def _get_for_doc(self, doc_id: str) -> list[str]:
        """Get accumulated knowledge for a single document."""
        consolidated = self._consolidated.get(doc_id, "")
        raw_facts = self._doc_knowledge.get(doc_id, [])

        if consolidated:
            return [consolidated]

        if raw_facts:
            return raw_facts[-8:]  # Most recent 8 facts

        return []

    def get_stats(self) -> dict[str, Any]:
        """Get consolidation statistics."""
        return {
            "documents_tracked": len(self._doc_knowledge),
            "total_questions": sum(self._question_counts.values()),
            "consolidated_count": len(self._consolidated),
            "per_doc": {
                doc_id: count
                for doc_id, count in self._question_counts.items()
            },
        }

    def clear_doc(self, doc_id: str) -> None:
        """Clear knowledge for a specific document."""
        self._doc_knowledge.pop(doc_id, None)
        self._question_counts.pop(doc_id, None)
        self._consolidated.pop(doc_id, None)

    def clear_all(self) -> None:
        """Clear all accumulated knowledge."""
        self._doc_knowledge.clear()
        self._question_counts.clear()
        self._consolidated.clear()


# Global singleton (thread-safe double-checked locking)
_session_consolidation: SessionConsolidation | None = None
_consolidation_lock = threading.Lock()


def get_session_consolidation(
    interval: int = 3,
    max_tokens: int = 500,
) -> SessionConsolidation:
    """Get or create the global session consolidation instance (thread-safe)."""
    global _session_consolidation
    if _session_consolidation is None:
        with _consolidation_lock:
            if _session_consolidation is None:
                _session_consolidation = SessionConsolidation(
                    interval=interval,
                    max_tokens=max_tokens,
                )
    return _session_consolidation


def reset_session_consolidation() -> None:
    """Reset the global instance (useful for testing)."""
    global _session_consolidation
    with _consolidation_lock:
        _session_consolidation = None
