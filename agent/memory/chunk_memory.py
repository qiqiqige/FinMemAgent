from __future__ import annotations

"""Chunk-level memory — per-question evidence chunk management with LRU eviction.

Level 2 of Hierarchical Memory Manager (HMM).
Manages individual evidence chunks, tracks option coverage, and deduplicates
by content fingerprint.
"""

from typing import Any


class ChunkMemory:
    """Per-question chunk memory with dedup and LRU eviction."""

    def __init__(self, max_chunks: int = 256):
        self._max_chunks = max_chunks
        self._chunks: dict[str, dict[str, Any]] = {}  # chunk_id → chunk data
        self._fingerprints: set[str] = set()
        self._access_order: list[str] = []
        self._option_coverage: dict[str, set[str]] = {}  # option_letter → set of chunk_ids

    def add(self, chunk: dict[str, Any]) -> bool:
        """Add a chunk, returns True if actually added (not duplicate)."""
        cid = chunk.get("chunk_id", "")
        if not cid:
            return False

        fp = self._text_fingerprint(chunk.get("text", ""))
        if fp in self._fingerprints:
            return False

        if cid in self._chunks:
            # Already present, move to MRU
            self._access_order.remove(cid)
            self._access_order.append(cid)
            return False

        self._chunks[cid] = chunk
        self._fingerprints.add(fp)
        self._access_order.append(cid)
        self._evict_if_needed()
        return True

    def add_batch(self, chunks: list[dict[str, Any]]) -> int:
        """Add multiple chunks, return count of newly added."""
        added = 0
        for c in chunks:
            if self.add(c):
                added += 1
        return added

    def track_option_coverage(self, option_letter: str, chunk_ids: list[str]) -> None:
        """Record that these chunks are evidence for a specific option."""
        if option_letter not in self._option_coverage:
            self._option_coverage[option_letter] = set()
        self._option_coverage[option_letter].update(chunk_ids)

    def get_option_coverage(self) -> dict[str, float]:
        """Get per-option coverage stats."""
        result: dict[str, float] = {}
        total = len(self._option_coverage)
        if not total:
            return result
        for letter in self._option_coverage:
            result[letter] = len(self._option_coverage[letter]) / max(total, 1)
        return result

    def get_all(self) -> list[dict[str, Any]]:
        """Get all chunks in insertion order."""
        return [self._chunks[cid] for cid in self._access_order if cid in self._chunks]

    def clear(self) -> None:
        self._chunks.clear()
        self._fingerprints.clear()
        self._access_order.clear()
        self._option_coverage.clear()

    def _evict_if_needed(self) -> None:
        while len(self._chunks) > self._max_chunks:
            oldest = self._access_order.pop(0)
            self._fingerprints.discard(
                self._text_fingerprint(self._chunks.get(oldest, {}).get("text", ""))
            )
            self._chunks.pop(oldest, None)

    @staticmethod
    def _text_fingerprint(text: str) -> str:
        """Simple content fingerprint: first N + last N chars."""
        t = text.strip()
        if len(t) <= 80:
            return t
        return t[:40] + "|" + t[-40:]
