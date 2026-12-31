"""Versioned Qdrant collection lifecycle and idempotent incremental indexing.

The module keeps collection schema and document-index state explicit. It accepts an
embedding provider by duck typing so the deterministic development provider and
future remote providers share the same lifecycle contract.
"""
from __future__ import annotations

import hashlib
import json
import math
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from backend.app.document.models import DocumentChunk, ParseResult
from backend.app.retrieval.qdrant_store import deterministic_embedding, point_id


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fingerprint(*parts: Any) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if isinstance(value, datetime):
        return value.isoformat()
    return value


@dataclass(frozen=True)
class CollectionSpec:
    collection_name: str = "financial_evidence"
    index_version: str = "v1"
    embedding_provider: str = "deterministic"
    embedding_model: str = "hashing-64"
    model_revision: str = "local"
    dimensions: int = 64
    distance: str = "cosine"
    payload_schema_version: str = "v1"
    created_at: str = field(default_factory=_now)

    @property
    def embedding_fingerprint(self) -> str:
        return _fingerprint(
            self.embedding_provider,
            self.embedding_model,
            self.model_revision,
            self.dimensions,
            self.distance.lower(),
            self.payload_schema_version,
        )

    @property
    def fingerprint(self) -> str:
        return self.embedding_fingerprint

    def to_dict(self) -> Dict[str, Any]:
        output = asdict(self)
        output["embedding_fingerprint"] = self.embedding_fingerprint
        return output

    def compatible_with(self, other: "CollectionSpec") -> bool:
        return (
            self.dimensions == other.dimensions
            and self.distance.lower() == other.distance.lower()
            and self.payload_schema_version == other.payload_schema_version
            and self.embedding_fingerprint == other.embedding_fingerprint
        )


@dataclass
class IndexPlan:
    doc_id: str
    content_hash: str
    parser_version: str
    embedding_fingerprint: str
    chunk_count: int
    status: str = "planned"
    reason: str = ""
    previous_content_hash: Optional[str] = None

    @property
    def skipped_unchanged(self) -> bool:
        return self.status == "skipped_unchanged"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class IndexResult:
    doc_id: str
    content_hash: str
    parser_version: str
    embedding_fingerprint: str
    chunk_count: int
    upserted_count: int = 0
    deleted_count: int = 0
    status: str = "planned"
    error: Optional[str] = None
    failure_ranges: List[str] = field(default_factory=list)
    started_at: str = field(default_factory=_now)
    finished_at: Optional[str] = None

    @property
    def skipped_unchanged(self) -> bool:
        return self.status == "skipped_unchanged"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class CollectionSchemaMismatch(RuntimeError):
    """The requested vector schema differs from an existing collection."""


class IndexManifestStore:
    """Small JSONL manifest store for local development and tests."""

    def __init__(self, path: Optional[str | Path] = None) -> None:
        self.path = Path(path) if path else None
        self._records: Dict[str, Dict[str, Any]] = {}
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                key = self._key(record.get("doc_id", ""), record.get("embedding_fingerprint", ""))
                if key:
                    self._records[key] = record

    @staticmethod
    def _key(doc_id: str, fingerprint: str) -> str:
        return f"{doc_id}|{fingerprint}" if doc_id and fingerprint else ""

    def get(self, doc_id: str, embedding_fingerprint: Optional[str] = None) -> Optional[Dict[str, Any]]:
        if embedding_fingerprint:
            return self._records.get(self._key(doc_id, embedding_fingerprint))
        candidates = [record for key, record in self._records.items() if key.startswith(f"{doc_id}|")]
        return candidates[-1] if candidates else None

    def put(self, record: Mapping[str, Any]) -> None:
        value = dict(record)
        key = self._key(str(value.get("doc_id", "")), str(value.get("embedding_fingerprint", "")))
        if not key:
            raise ValueError("manifest records require doc_id and embedding_fingerprint")
        self._records[key] = value
        self._flush()

    upsert = put
    save = put

    def delete(self, doc_id: str, embedding_fingerprint: Optional[str] = None) -> int:
        keys = [key for key, record in self._records.items() if record.get("doc_id") == doc_id and (not embedding_fingerprint or record.get("embedding_fingerprint") == embedding_fingerprint)]
        for key in keys:
            self._records.pop(key, None)
        self._flush()
        return len(keys)

    def values(self) -> List[Dict[str, Any]]:
        return list(self._records.values())

    def _flush(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(record, ensure_ascii=False, sort_keys=True) for record in self._records.values()]
        self.path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


class QdrantLifecycle:
    """Owns one versioned collection and its incremental document state."""

    def __init__(
        self,
        *,
        spec: Optional[CollectionSpec] = None,
        provider: Any = None,
        url: str = "",
        path: str | Path = "runtime/qdrant",
        client: Any = None,
        manifest_store: Any = None,
        batch_size: int = 32,
        collection_name: Optional[str] = None,
        index_version: Optional[str] = None,
        dimensions: Optional[int] = None,
    ) -> None:
        if spec is None and provider is not None and getattr(provider, "spec", None) is not None:
            provider_spec = provider.spec
            self.spec = CollectionSpec(
                embedding_provider=str(getattr(provider_spec, "provider_name", "deterministic")),
                embedding_model=str(getattr(provider_spec, "model_name", "embedding")),
                model_revision=str(getattr(provider_spec, "model_revision", "unknown")),
                dimensions=int(getattr(provider_spec, "dimensions", 64)),
                distance=str(getattr(provider_spec, "distance", "cosine")),
            )
        else:
            self.spec = spec or CollectionSpec(
                collection_name=collection_name or "financial_evidence",
                index_version=index_version or "v1",
                dimensions=dimensions or 64,
            )
        if spec is not None and (collection_name or index_version or dimensions):
            self.spec = CollectionSpec(
                collection_name=collection_name or self.spec.collection_name,
                index_version=index_version or self.spec.index_version,
                embedding_provider=self.spec.embedding_provider,
                embedding_model=self.spec.embedding_model,
                model_revision=self.spec.model_revision,
                dimensions=dimensions or self.spec.dimensions,
                distance=self.spec.distance,
                payload_schema_version=self.spec.payload_schema_version,
                created_at=self.spec.created_at,
            )
        self.provider = provider or _DefaultEmbeddingProvider(self.spec)
        provider_spec = getattr(self.provider, "spec", None)
        if provider_spec is not None and int(getattr(provider_spec, "dimensions", self.spec.dimensions)) != self.spec.dimensions:
            raise ValueError("embedding provider dimensions do not match collection spec")
        self.batch_size = max(1, int(batch_size))
        self.storage_mode = "server" if url else "local_persistent"
        self._models = None
        if client is not None:
            self.client = client
        else:
            try:
                from qdrant_client import QdrantClient, models
            except Exception as exc:
                raise RuntimeError("qdrant-client is required for QdrantLifecycle") from exc
            self._models = models
            if url:
                self.client = QdrantClient(url=url, check_compatibility=False)
            else:
                local_path = Path(path)
                local_path.mkdir(parents=True, exist_ok=True)
                self.client = QdrantClient(path=str(local_path))
        if self._models is None:
            try:
                from qdrant_client import models
                self._models = models
            except Exception:
                self._models = None
        if manifest_store is None:
            manifest_path = None if url else Path(path) / "index_manifest.jsonl"
            manifest_store = IndexManifestStore(manifest_path)
        self.manifest_store = manifest_store
        self.ensure_collection()

    def _distance_model(self) -> Any:
        if self._models is None:
            return self.spec.distance
        return getattr(self._models.Distance, self.spec.distance.upper(), self._models.Distance.COSINE)

    def _vector_size_from_collection(self, info: Any) -> Optional[int]:
        config = getattr(info, "config", None)
        params = getattr(config, "params", None) if config else None
        vectors = getattr(params, "vectors", None) if params else None
        if vectors is None and isinstance(params, Mapping):
            vectors = params.get("vectors")
        if isinstance(vectors, Mapping):
            vectors = vectors.get("size")
        return int(vectors.size) if hasattr(vectors, "size") else int(vectors) if vectors is not None else None

    def _vector_distance_from_collection(self, info: Any) -> Optional[str]:
        config = getattr(info, "config", None)
        params = getattr(config, "params", None) if config else None
        vectors = getattr(params, "vectors", None) if params else None
        distance = getattr(vectors, "distance", None) if vectors is not None else None
        if distance is None and isinstance(vectors, Mapping):
            distance = vectors.get("distance")
        if distance is None:
            return None
        return str(getattr(distance, "value", distance)).lower()

    def ensure_collection(self, spec: Optional[CollectionSpec] = None) -> Dict[str, Any]:
        requested = spec or self.spec
        self.spec = requested
        exists = bool(self.client.collection_exists(requested.collection_name))
        if not exists:
            if self._models is None:
                raise RuntimeError("qdrant models are unavailable")
            self.client.create_collection(
                collection_name=requested.collection_name,
                vectors_config=self._models.VectorParams(size=requested.dimensions, distance=self._distance_model()),
            )
            return {"created": True, "collection": requested.collection_name, "spec": requested.to_dict()}
        info = self.client.get_collection(requested.collection_name)
        size = self._vector_size_from_collection(info)
        if size is not None and size != requested.dimensions:
            raise CollectionSchemaMismatch(f"collection dimension {size} != requested {requested.dimensions}")
        distance = self._vector_distance_from_collection(info)
        if distance is not None and distance != requested.distance.lower():
            raise CollectionSchemaMismatch(f"collection distance {distance} != requested {requested.distance.lower()}")
        return {"created": False, "collection": requested.collection_name, "spec": requested.to_dict(), "compatible": True}

    def _manifest_get(self, doc_id: str, fingerprint: Optional[str] = None) -> Optional[Dict[str, Any]]:
        getter = getattr(self.manifest_store, "get", None)
        if callable(getter):
            try:
                return getter(doc_id, fingerprint)
            except TypeError:
                return getter(doc_id)
        if isinstance(self.manifest_store, Mapping):
            return self.manifest_store.get(f"{doc_id}|{fingerprint}") or self.manifest_store.get(doc_id)
        records = getattr(self.manifest_store, "records", None)
        if callable(records):
            values = records()
            candidates = [
                record for record in values
                if getattr(record, "doc_id", None) == doc_id
                and (fingerprint is None or getattr(record, "embedding_fingerprint", None) == fingerprint)
            ]
            if candidates:
                value = candidates[-1]
                return value.to_dict() if hasattr(value, "to_dict") else dict(value)
        return None

    def _manifest_put(self, record: Mapping[str, Any]) -> None:
        for name in ("put", "upsert", "save"):
            method = getattr(self.manifest_store, name, None)
            if callable(method):
                method(dict(record))
                return
        append = getattr(self.manifest_store, "append", None)
        if callable(append):
            try:
                from backend.app.retrieval.index_manifest import IndexRecord

                append(IndexRecord.from_dict(dict(record)))
                return
            except Exception:
                pass
        if isinstance(self.manifest_store, dict):
            self.manifest_store[f"{record.get('doc_id')}|{record.get('embedding_fingerprint')}"] = dict(record)

    def _manifest_delete(self, doc_id: str) -> int:
        method = getattr(self.manifest_store, "delete", None)
        if callable(method):
            return int(method(doc_id))
        remove = getattr(self.manifest_store, "remove_document", None)
        if callable(remove):
            return int(remove(doc_id))
        if isinstance(self.manifest_store, dict):
            keys = [key for key, record in self.manifest_store.items() if record.get("doc_id") == doc_id]
            for key in keys:
                del self.manifest_store[key]
            return len(keys)
        return 0

    def _manifest_values(self) -> List[Dict[str, Any]]:
        values = getattr(self.manifest_store, "values", None)
        if callable(values):
            return [dict(value) for value in values()]
        if isinstance(self.manifest_store, Mapping):
            return [dict(value) for value in self.manifest_store.values()]
        records = getattr(self.manifest_store, "records", None)
        if callable(records):
            return [value.to_dict() if hasattr(value, "to_dict") else dict(value) for value in records()]
        return []

    def plan_index(self, result: ParseResult) -> IndexPlan:
        doc_id = result.manifest.doc_id
        content_hash = result.manifest.content_hash
        parser_version = str(getattr(result.manifest, "version", None) or "document-parser")
        fingerprint = self.spec.embedding_fingerprint
        existing = self._manifest_get(doc_id, fingerprint)
        if existing and existing.get("status") == "succeeded" and existing.get("content_hash") == content_hash:
            return IndexPlan(doc_id, content_hash, parser_version, fingerprint, len(result.chunks), status="skipped_unchanged", reason="same_content_and_embedding")
        previous = self._manifest_get(doc_id)
        return IndexPlan(doc_id, content_hash, parser_version, fingerprint, len(result.chunks), status="planned", reason="new_document" if not previous else "content_changed", previous_content_hash=(previous or {}).get("content_hash"))

    def _provider_metadata(self) -> Dict[str, Any]:
        return {
            "provider": str(getattr(self.provider, "provider_name", getattr(self.provider, "name", self.spec.embedding_provider))),
            "model": str(getattr(self.provider, "model_name", self.spec.embedding_model)),
            "revision": str(getattr(self.provider, "model_revision", self.spec.model_revision)),
        }

    def _embed(self, texts: Sequence[str]) -> List[List[float]]:
        method = getattr(self.provider, "embed_documents", None)
        if callable(method):
            vectors = method(list(texts))
        else:
            vectors = [self.provider(text) for text in texts]
        vectors = [list(map(float, vector)) for vector in vectors]
        if len(vectors) != len(texts) or any(len(vector) != self.spec.dimensions for vector in vectors):
            raise ValueError("embedding provider returned an incompatible vector shape")
        return vectors

    def _filter(self, *, doc_id: Optional[str] = None) -> Any:
        if self._models is None:
            return {"doc_id": doc_id} if doc_id else None
        conditions = [self._models.FieldCondition(key="index_version", match=self._models.MatchValue(value=self.spec.index_version)), self._models.FieldCondition(key="embedding_fingerprint", match=self._models.MatchValue(value=self.spec.embedding_fingerprint))]
        if doc_id:
            conditions.append(self._models.FieldCondition(key="doc_id", match=self._models.MatchValue(value=doc_id)))
        return self._models.Filter(must=conditions)

    def _count(self, filter_value: Any = None) -> int:
        method = getattr(self.client, "count", None)
        if not callable(method):
            return 0
        try:
            response = method(collection_name=self.spec.collection_name, count_filter=filter_value, exact=True)
        except TypeError:
            response = method(self.spec.collection_name, count_filter=filter_value, exact=True)
        return int(getattr(response, "count", response if isinstance(response, int) else 0))

    def _delete_filter(self, filter_value: Any) -> int:
        before = self._count(filter_value)
        method = getattr(self.client, "delete", None)
        if not callable(method):
            return 0
        selector = filter_value
        if self._models is not None and filter_value is not None:
            selector = self._models.FilterSelector(filter=filter_value)
        try:
            method(collection_name=self.spec.collection_name, points_selector=selector, wait=True)
        except TypeError:
            method(self.spec.collection_name, points_selector=selector, wait=True)
        return before

    def upsert_incremental(self, result: ParseResult) -> IndexResult:
        plan = self.plan_index(result)
        operation = IndexResult(plan.doc_id, plan.content_hash, plan.parser_version, plan.embedding_fingerprint, plan.chunk_count, status=plan.status)
        if plan.skipped_unchanged:
            operation.finished_at = _now()
            return operation
        self._manifest_put({**operation.to_dict(), "status": "running", "collection_name": self.spec.collection_name, "index_version": self.spec.index_version})
        try:
            operation.deleted_count = self._delete_filter(self._filter(doc_id=plan.doc_id)) if plan.previous_content_hash else 0
            chunks = list(result.chunks)
            for start in range(0, len(chunks), self.batch_size):
                batch = chunks[start : start + self.batch_size]
                vectors = self._embed([chunk.text for chunk in batch])
                points: List[Any] = []
                for chunk, vector in zip(batch, vectors):
                    payload = {
                        "evidence_id": chunk.evidence_id,
                        "doc_id": chunk.doc_id,
                        "doc_version_key": f"{chunk.doc_id}:{plan.content_hash}",
                        "content_hash": plan.content_hash,
                        "parser_version": plan.parser_version,
                        "embedding_fingerprint": plan.embedding_fingerprint,
                        "index_version": self.spec.index_version,
                        "page": chunk.page,
                        "parent_id": chunk.parent_id,
                        "table_id": chunk.table_id,
                        "kind": chunk.kind,
                        "text": chunk.text,
                        "token_count": chunk.token_count,
                        "fact_ids": chunk.fact_ids,
                        "support_score": chunk.support_score,
                        "metadata": chunk.metadata,
                        "indexed_at": _now(),
                    }
                    if self._models is not None:
                        points.append(self._models.PointStruct(id=point_id(chunk.evidence_id), vector=vector, payload=payload))
                    else:
                        points.append({"id": point_id(chunk.evidence_id), "vector": vector, "payload": payload})
                if points:
                    self.client.upsert(collection_name=self.spec.collection_name, points=points, wait=True)
                    operation.upserted_count += len(points)
            operation.status = "succeeded"
        except Exception as exc:
            operation.status = "failed"
            operation.error = f"{type(exc).__name__}: {exc}"
            operation.failure_ranges.append(f"0:{plan.chunk_count}")
        operation.finished_at = _now()
        self._manifest_put({**operation.to_dict(), "collection_name": self.spec.collection_name, "index_version": self.spec.index_version})
        return operation

    def delete_document(self, doc_id: str) -> Dict[str, Any]:
        deleted = self._delete_filter(self._filter(doc_id=doc_id))
        manifests = self._manifest_delete(doc_id)
        return {"doc_id": doc_id, "deleted_count": deleted, "manifest_deleted_count": manifests, "status": "succeeded"}

    def reconcile(self) -> Dict[str, Any]:
        records = self._manifest_values()
        stale = [record for record in records if record.get("status") not in {"succeeded", "skipped_unchanged"}]
        points_count = self._count(self._filter())
        expected = sum(int(record.get("upserted_count", 0)) for record in records if record.get("status") == "succeeded")
        return {"collection": self.spec.collection_name, "index_version": self.spec.index_version, "points_count": points_count, "expected_points": expected, "stale_manifest_count": len(stale), "stale_manifests": stale, "status": "clean" if not stale else "attention"}

    def rebuild(self, target_collection: Optional[str] = None, *, dry_run: bool = True) -> Dict[str, Any]:
        target = target_collection or f"{self.spec.collection_name}__rebuild__{self.spec.embedding_fingerprint}"
        report = {"source_collection": self.spec.collection_name, "target_collection": target, "dry_run": dry_run, "embedding_fingerprint": self.spec.embedding_fingerprint, "status": "planned"}
        if not dry_run:
            report["status"] = "ready_for_backfill"
        return report

    def health(self) -> Dict[str, Any]:
        try:
            exists = bool(self.client.collection_exists(self.spec.collection_name))
            info = self.client.get_collection(self.spec.collection_name) if exists else None
            return {"ok": exists, "status": "reachable" if exists else "missing", "storage_mode": self.storage_mode, "collection": self.spec.collection_name, "index_version": self.spec.index_version, "spec": self.spec.to_dict(), "points_count": self._count(self._filter()) if exists else 0, "manifest_status_counts": self._manifest_status_counts(), "collection_info": _jsonable(info)}
        except Exception as exc:
            return {"ok": False, "status": "unavailable", "storage_mode": self.storage_mode, "collection": self.spec.collection_name, "error": f"{type(exc).__name__}: {exc}"}

    def _manifest_status_counts(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for record in self._manifest_values():
            status = str(record.get("status", "unknown"))
            counts[status] = counts.get(status, 0) + 1
        return counts


class _DefaultEmbeddingProvider:
    provider_name = "deterministic"
    model_name = "hashing-64"
    model_revision = "local"

    def __init__(self, spec: CollectionSpec) -> None:
        self.dimensions = spec.dimensions

    def embed_documents(self, texts: Sequence[str]) -> List[List[float]]:
        return [deterministic_embedding(text, self.dimensions) for text in texts]


VersionedQdrantStore = QdrantLifecycle
QdrantIndexLifecycle = QdrantLifecycle
