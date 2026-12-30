from __future__ import annotations

"""Persistent Qdrant evidence index with a deterministic local embedding.

The embedding is deliberately small and explainable for local development. A
production deployment can replace it with a trained embedding model while the
evidence payload and IDs stay stable.
"""

import hashlib
import math
import re
import uuid
from pathlib import Path
from typing import Any, Iterable, Sequence

from backend.app.document.models import DocumentChunk


def _tokens(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", text.lower())


def deterministic_embedding(text: str, dimensions: int = 64) -> list[float]:
    vector = [0.0] * dimensions
    for token in _tokens(text):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        vector[index] += 1.0 if digest[4] % 2 else -1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def point_id(evidence_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, evidence_id))


class QdrantEvidenceStore:
    def __init__(
        self,
        *,
        url: str = "",
        path: str | Path = "runtime/qdrant",
        collection: str = "financial_evidence",
        dimensions: int = 64,
    ) -> None:
        from qdrant_client import QdrantClient, models

        self._models = models
        self.collection = collection
        self.dimensions = dimensions
        if url:
            # The mirror currently ships qdrant-client 1.16 while the Docker
            # image is 1.21. The REST API used here is compatible, and the
            # explicit flag avoids a startup warning while the mirror catches
            # up. Deployments can remove it after upgrading the client.
            self.client = QdrantClient(url=url, check_compatibility=False)
            self.storage_mode = "server"
        else:
            local_path = Path(path)
            local_path.mkdir(parents=True, exist_ok=True)
            self.client = QdrantClient(path=str(local_path))
            self.storage_mode = "local_persistent"
        if not self.client.collection_exists(collection):
            self.client.create_collection(
                collection_name=collection,
                vectors_config=models.VectorParams(size=dimensions, distance=models.Distance.COSINE),
            )

    def upsert_chunks(self, chunks: Iterable[DocumentChunk]) -> int:
        points = []
        for chunk in chunks:
            points.append(
                self._models.PointStruct(
                    id=point_id(chunk.evidence_id),
                    vector=deterministic_embedding(chunk.text, self.dimensions),
                    payload={
                        "evidence_id": chunk.evidence_id,
                        "doc_id": chunk.doc_id,
                        "page": chunk.page,
                        "parent_id": chunk.parent_id,
                        "table_id": chunk.table_id,
                        "kind": chunk.kind,
                        "text": chunk.text,
                        "token_count": chunk.token_count,
                        "fact_ids": chunk.fact_ids,
                        "support_score": chunk.support_score,
                        "metadata": chunk.metadata,
                    },
                )
            )
        if points:
            self.client.upsert(collection_name=self.collection, points=points, wait=True)
        return len(points)

    def search(self, query: str, *, top_k: int = 8, doc_ids: Sequence[str] | None = None) -> list[dict[str, Any]]:
        query_filter = None
        if doc_ids:
            query_filter = self._models.Filter(
                must=[self._models.FieldCondition(key="doc_id", match=self._models.MatchAny(any=list(doc_ids)))]
            )
        response = self.client.query_points(
            collection_name=self.collection,
            query=deterministic_embedding(query, self.dimensions),
            query_filter=query_filter,
            limit=top_k,
            with_payload=True,
        )
        result: list[dict[str, Any]] = []
        for point in response.points:
            payload = dict(point.payload or {})
            score = float(point.score or 0.0)
            payload["support_score"] = min(1.0, max(0.05, 0.35 + score / 2.0))
            payload["citation"] = {
                "evidence_id": payload.get("evidence_id", str(point.id)),
                "doc_id": payload.get("doc_id", ""),
                "page": payload.get("page"),
                "locator": payload.get("evidence_id", str(point.id)),
                "quote": str(payload.get("text", ""))[:800],
                "support_score": payload["support_score"],
            }
            result.append(payload)
        return result

    def health(self) -> dict[str, Any]:
        try:
            collections = self.client.get_collections()
            return {
                "ok": True,
                "status": "reachable",
                "storage_mode": self.storage_mode,
                "collection": self.collection,
                "collection_count": len(collections.collections),
            }
        except Exception as exc:
            return {"ok": False, "status": "unavailable", "error": type(exc).__name__}

    def close(self) -> None:
        close = getattr(self.client, "close", None)
        if close:
            close()
