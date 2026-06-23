from __future__ import annotations

"""Document-level memory — caches document metadata and chunks across questions.

Level 1 of Hierarchical Memory Manager (HMM).
Only stores doc metadata and previously-retrieved chunk IDs; actual chunk
text is managed by ChunkMemory.

Thread-safe: all public methods are guarded by ``threading.Lock``.
"""

import threading
from typing import Any


class DocMemory:
    """Document-level cache with cross-question reuse.

    Stores document metadata, heading structures, and a set of previously
    retrieved chunk IDs for each document to accelerate subsequent questions
    on the same document.
    """

    def __init__(self, max_docs: int = 32):
        self._max_docs = max_docs
        # doc_id → {meta, chunk_ids: set, headings: list}
        self._cache: dict[str, dict[str, Any]] = {}
        self._hits = 0
        self._misses = 0
        self._access_order: list[str] = []
        self._lock = threading.Lock()

    def register_doc(
        self,
        doc_id: str,
        meta: dict[str, Any] | None = None,
        headings: list[str] | None = None,
    ) -> None:
        """Register a document in the cache. Thread-safe."""
        with self._lock:
            if doc_id in self._cache:
                self._access_order.remove(doc_id)
            self._cache[doc_id] = {
                "meta": meta or {},
                "headings": headings or [],
                "chunk_ids": set(),
            }
            self._access_order.append(doc_id)
            self._evict_if_needed()

    def cache_chunks(self, doc_id: str, chunk_ids: list[str]) -> None:
        """Record that these chunk IDs have been retrieved for a document. Thread-safe."""
        with self._lock:
            if doc_id not in self._cache:
                self._cache[doc_id] = {
                    "meta": {},
                    "headings": [],
                    "chunk_ids": set(),
                }
                self._access_order.append(doc_id)
            self._cache[doc_id]["chunk_ids"].update(chunk_ids)
            self._evict_if_needed()

    def get_cached_chunks(self, doc_id: str) -> set[str]:
        """Get previously cached chunk IDs for a document. Thread-safe."""
        with self._lock:
            if doc_id not in self._cache:
                self._misses += 1
                return set()
            self._hits += 1
            # Move to end (MRU)
            if doc_id in self._access_order:
                self._access_order.remove(doc_id)
            self._access_order.append(doc_id)
            return self._cache[doc_id].get("chunk_ids", set())

    def get_meta(self, doc_id: str) -> dict[str, Any]:
        """Get document metadata from cache. Thread-safe."""
        with self._lock:
            entry = self._cache.get(doc_id, {})
            return dict(entry.get("meta", {}))

    def lookup(self, doc_ids: list[str]) -> dict[str, Any]:
        """Look up multiple documents at once. Thread-safe.

        Returns {"hits": set of doc_ids, "misses": set of doc_ids,
                 "cached_chunk_ids": set of all cached chunk IDs}.
        """
        with self._lock:
            hits: set[str] = set()
            misses: set[str] = set()
            all_cached_chunks: set[str] = set()

            for did in doc_ids:
                if did in self._cache:
                    hits.add(did)
                    all_cached_chunks.update(self._cache[did].get("chunk_ids", set()))
                else:
                    misses.add(did)

            self._hits += len(hits)
            self._misses += len(misses)
            return {
                "hits": hits,
                "misses": misses,
                "cached_chunk_ids": all_cached_chunks,
            }

    def _evict_if_needed(self) -> None:
        """Must be called while holding self._lock."""
        while len(self._cache) > self._max_docs:
            oldest = self._access_order.pop(0)
            self._cache.pop(oldest, None)

    @property
    def hit_rate(self) -> float:
        with self._lock:
            total = self._hits + self._misses
            return self._hits / total if total > 0 else 0.0


# Global singleton (thread-safe double-checked locking)
_doc_memory_instance: DocMemory | None = None
_doc_memory_lock = threading.Lock()


def get_doc_memory(max_docs: int = 32) -> DocMemory:
    """Get or create the global DocMemory singleton (thread-safe)."""
    global _doc_memory_instance
    if _doc_memory_instance is None:
        with _doc_memory_lock:
            if _doc_memory_instance is None:
                _doc_memory_instance = DocMemory(max_docs=max_docs)
    return _doc_memory_instance


def reset_doc_memory() -> None:
    """Reset the global instance (useful for testing)."""
    global _doc_memory_instance
    with _doc_memory_lock:
        _doc_memory_instance = None
