from __future__ import annotations

"""Explainable lexical retrieval for parsed financial evidence.

The implementation is dependency-light and uses an in-memory BM25 index. A
PostgreSQL FTS5 or Qdrant adapter can implement the same ``search`` contract
later. The index never calls a model and therefore cannot silently introduce a
semantic reranker into the evidence boundary.
"""

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from backend.app.document.models import DocumentChunk


def tokenize(text: str) -> list[str]:
    normalized = text.lower().strip()
    terms: list[str] = []
    for token in re.findall(r"[a-z][a-z0-9_./%-]*|\d+(?:\.\d+)?%?|[\u4e00-\u9fff]", normalized):
        terms.append(token)
    chinese = "".join(ch for ch in normalized if "\u4e00" <= ch <= "\u9fff")
    terms.extend(chinese[i : i + 2] for i in range(max(0, len(chinese) - 1)))
    return terms or normalized.split()


@dataclass(frozen=True)
class QueryPlan:
    raw_query: str
    queries: tuple[str, ...]
    doc_ids: tuple[str, ...] = ()
    table_only: bool = False
    option_key: str | None = None


@dataclass
class LexicalIndex:
    k1: float = 1.2
    b: float = 0.75
    _chunks: dict[str, DocumentChunk] = field(default_factory=dict)
    _terms: dict[str, list[str]] = field(default_factory=dict)
    _lengths: dict[str, int] = field(default_factory=dict)
    _df: Counter[str] = field(default_factory=Counter)

    def add(self, chunks: Iterable[DocumentChunk]) -> None:
        for chunk in chunks:
            if chunk.evidence_id in self._chunks:
                self.remove(chunk.evidence_id)
            tokens = tokenize(chunk.text)
            self._chunks[chunk.evidence_id] = chunk
            self._terms[chunk.evidence_id] = tokens
            self._lengths[chunk.evidence_id] = len(tokens)
            for term in set(tokens):
                self._df[term] += 1

    def remove(self, evidence_id: str) -> None:
        tokens = self._terms.pop(evidence_id, [])
        for term in set(tokens):
            self._df[term] -= 1
            if self._df[term] <= 0:
                del self._df[term]
        self._lengths.pop(evidence_id, None)
        self._chunks.pop(evidence_id, None)

    @property
    def size(self) -> int:
        return len(self._chunks)

    def search(self, plan: QueryPlan, top_k: int = 8) -> list[tuple[DocumentChunk, float]]:
        if top_k < 1:
            raise ValueError("top_k must be positive")
        allowed_docs = set(plan.doc_ids)
        avg_len = sum(self._lengths.values()) / max(1, len(self._lengths))
        scores: dict[str, float] = defaultdict(float)
        for query in plan.queries:
            query_counts = Counter(tokenize(query))
            for evidence_id, terms in self._terms.items():
                chunk = self._chunks[evidence_id]
                if allowed_docs and chunk.doc_id not in allowed_docs:
                    continue
                if plan.table_only and chunk.kind != "table":
                    continue
                frequencies = Counter(terms)
                score = 0.0
                for term, qtf in query_counts.items():
                    tf = frequencies.get(term, 0)
                    if not tf:
                        continue
                    df = self._df.get(term, 0)
                    idf = math.log(1 + (len(self._chunks) - df + 0.5) / (df + 0.5))
                    norm = tf + self.k1 * (1 - self.b + self.b * len(terms) / max(1, avg_len))
                    score += idf * (tf * (self.k1 + 1) / norm) * min(2.0, qtf)
                if score:
                    if chunk.kind == "table":
                        score *= 1.12
                    elif chunk.kind == "child":
                        score *= 1.04
                    scores[evidence_id] += score
        ranked = sorted(scores.items(), key=lambda item: (item[1], item[0]), reverse=True)
        return [(self._chunks[evidence_id], round(score, 6)) for evidence_id, score in ranked[:top_k]]

    def all_chunks(self) -> list[DocumentChunk]:
        return list(self._chunks.values())


def build_query_plan(
    query: str,
    *,
    options: dict[str, str] | None = None,
    doc_ids: Sequence[str] | None = None,
    table_only: bool = False,
) -> QueryPlan:
    queries = [query]
    for key, value in sorted((options or {}).items()):
        queries.append(f"{query} {value}")
        queries.append(value)
    return QueryPlan(
        raw_query=query,
        queries=tuple(dict.fromkeys(item.strip() for item in queries if item.strip())),
        doc_ids=tuple(doc_ids or ()),
        table_only=table_only,
    )
