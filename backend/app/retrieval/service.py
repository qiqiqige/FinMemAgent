from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from backend.app.document.models import DocumentChunk, ParseResult
from backend.app.retrieval.index import LexicalIndex, build_query_plan


def _candidate(chunk: DocumentChunk, score: float, query: str) -> dict[str, Any]:
    support = min(1.0, max(0.05, 0.35 + score / 8.0))
    return {
        "evidence_id": chunk.evidence_id,
        "doc_id": chunk.doc_id,
        "page": chunk.page,
        "parent_id": chunk.parent_id,
        "table_id": chunk.table_id,
        "text": chunk.text,
        "kind": "table" if chunk.kind == "table" else "paragraph",
        "token_count": chunk.token_count,
        "fact_ids": chunk.fact_ids,
        "support_score": support,
        "citation": {
            "doc_id": chunk.doc_id,
            "page": chunk.page,
            "locator": chunk.evidence_id,
            "quote": chunk.text[:800],
            "support_score": support,
        },
        "metadata": {**chunk.metadata, "section": chunk.section, "query": query},
    }


@dataclass
class RetrievalService:
    index: LexicalIndex = field(default_factory=LexicalIndex)
    _parent_lookup: dict[str, DocumentChunk] = field(default_factory=dict)

    def add_result(self, result: ParseResult) -> None:
        self.index.add(result.chunks)
        self._parent_lookup.update({c.evidence_id: c for c in result.chunks if c.kind == "parent"})

    def add_chunks(self, chunks: Iterable[DocumentChunk]) -> None:
        chunks = list(chunks)
        self.index.add(chunks)
        self._parent_lookup.update({c.evidence_id: c for c in chunks if c.kind == "parent"})

    def search(
        self,
        query: str,
        *,
        doc_ids: Sequence[str] | None = None,
        options: dict[str, str] | None = None,
        top_k: int = 8,
        table_only: bool = False,
        include_parents: bool = False,
    ) -> list[dict[str, Any]]:
        plan = build_query_plan(query, options=options, doc_ids=doc_ids, table_only=table_only)
        ranked = self.index.search(plan, top_k=max(top_k * 2, top_k))
        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()
        for chunk, score in ranked:
            item = _candidate(chunk, score, query)
            if item["evidence_id"] in seen:
                continue
            seen.add(item["evidence_id"])
            candidates.append(item)
            if include_parents and chunk.parent_id and chunk.parent_id in self._parent_lookup:
                parent = self._parent_lookup[chunk.parent_id]
                if parent.evidence_id not in seen:
                    seen.add(parent.evidence_id)
                    candidates.append(_candidate(parent, score * 0.65, query))
            if len(candidates) >= top_k:
                break
        return candidates[:top_k]

    def search_options(
        self,
        question: str,
        options: dict[str, str],
        *,
        doc_ids: Sequence[str] | None = None,
        top_k_each: int = 4,
    ) -> list[dict[str, Any]]:
        merged: dict[str, dict[str, Any]] = {}
        for key, option in sorted(options.items()):
            for item in self.search(
                question,
                options={key: option},
                doc_ids=doc_ids,
                top_k=top_k_each,
                include_parents=True,
            ):
                item = dict(item)
                item.setdefault("metadata", {})["option_key"] = key
                previous = merged.get(item["evidence_id"])
                if previous is None or item["support_score"] > previous["support_score"]:
                    merged[item["evidence_id"]] = item
        by_doc: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in merged.values():
            by_doc[item["doc_id"]].append(item)
        ordered_docs = sorted(by_doc, key=lambda doc: max(x["support_score"] for x in by_doc[doc]), reverse=True)
        result: list[dict[str, Any]] = []
        limit = max(top_k_each * max(1, len(options)), top_k_each)
        while ordered_docs and len(result) < limit:
            for doc_id in list(ordered_docs):
                if by_doc[doc_id]:
                    chosen = max(by_doc[doc_id], key=lambda x: x["support_score"])
                    result.append(chosen)
                    by_doc[doc_id].remove(chosen)
                    if not by_doc[doc_id]:
                        ordered_docs.remove(doc_id)
                    if len(result) >= limit:
                        break
        return result
