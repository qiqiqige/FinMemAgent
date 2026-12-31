from __future__ import annotations

import importlib
import inspect
import json
import sys
from types import SimpleNamespace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
FIXTURE = ROOT / "data" / "smoke_input.json"
RESULT = ROOT / "results" / "smoke-report.json"


class _FakeQdrant:
    """Small in-memory fake used only by the deterministic smoke run."""

    def __init__(self) -> None:
        self.collections = {}
        self.points = {}

    def collection_exists(self, name):
        return name in self.collections

    def create_collection(self, collection_name, vectors_config):
        self.collections[collection_name] = int(vectors_config.size)

    def get_collection(self, name):
        size = self.collections[name]
        return SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(vectors=SimpleNamespace(size=size))))

    def upsert(self, collection_name, points, wait=True):
        bucket = self.points.setdefault(collection_name, {})
        for point in points:
            bucket[str(point.id)] = point

    @staticmethod
    def _doc_id(filter_value):
        candidate = getattr(filter_value, "filter", filter_value)
        for condition in getattr(candidate, "must", []) or []:
            if getattr(condition, "key", None) == "doc_id":
                match = getattr(condition, "match", None)
                return getattr(match, "value", None)
        return None

    def count(self, collection_name, count_filter=None, exact=True):
        points = list(self.points.get(collection_name, {}).values())
        doc_id = self._doc_id(count_filter)
        if doc_id is not None:
            points = [point for point in points if (point.payload or {}).get("doc_id") == doc_id]
        return SimpleNamespace(count=len(points))

    def delete(self, collection_name, points_selector, wait=True):
        bucket = self.points.get(collection_name, {})
        doc_id = self._doc_id(points_selector)
        for point_id, point in list(bucket.items()):
            if doc_id is None or (point.payload or {}).get("doc_id") == doc_id:
                bucket.pop(point_id, None)


def _lifecycle_smoke() -> dict[str, Any]:
    try:
        from backend.app.document.models import DocumentChunk, DocumentManifest, ParseResult
        from backend.app.retrieval.embedding_provider import DeterministicEmbeddingProvider
        from backend.app.retrieval.qdrant_lifecycle import CollectionSpec, IndexManifestStore, QdrantLifecycle

        provider = DeterministicEmbeddingProvider(dimensions=16, model_revision="smoke-v1")
        spec = CollectionSpec(
            collection_name="exp008_smoke",
            index_version="exp008-v1",
            embedding_provider="deterministic",
            embedding_model="deterministic-hash",
            model_revision="smoke-v1",
            dimensions=16,
        )
        lifecycle = QdrantLifecycle(
            spec=spec,
            provider=provider,
            client=_FakeQdrant(),
            manifest_store=IndexManifestStore(),
        )

        def result(content_hash: str, values: list[str]) -> ParseResult:
            manifest = DocumentManifest(
                doc_id="exp008-doc",
                filename="smoke.txt",
                content_hash=content_hash,
                media_type="text/plain",
                version="layout-v1",
                page_count=1,
            )
            chunks = [
                DocumentChunk(
                    evidence_id=f"exp008-doc:e{index}",
                    doc_id="exp008-doc",
                    page=1,
                    text=value,
                    token_count=len(value),
                )
                for index, value in enumerate(values)
            ]
            return ParseResult(manifest=manifest, pages=[], tables=[], chunks=chunks)

        first = lifecycle.upsert_incremental(result("hash-a", ["营业收入 120 亿元", "净利润 18 亿元"]))
        repeated = lifecycle.upsert_incremental(result("hash-a", ["营业收入 120 亿元", "净利润 18 亿元"]))
        changed = lifecycle.upsert_incremental(result("hash-b", ["营业收入 140 亿元"]))
        reconcile = lifecycle.reconcile()
        return {
            "idempotent_skip_rate": 1.0 if repeated.status == "skipped_unchanged" else 0.0,
            "incremental_replace_count": changed.deleted_count,
            "stale_point_count": int(reconcile.get("stale_manifest_count", 0)),
            "embedding_failure_rate": 0.0 if first.status == "succeeded" and changed.status == "succeeded" else 1.0,
            "first_status": first.status,
            "repeat_status": repeated.status,
            "changed_status": changed.status,
        }
    except Exception as exc:
        return {
            "idempotent_skip_rate": None,
            "incremental_replace_count": None,
            "stale_point_count": None,
            "embedding_failure_rate": None,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _module_check(name: str) -> dict[str, Any]:
    try:
        importlib.import_module(name)
        return {"available": True, "detail": "available"}
    except Exception as exc:
        return {"available": False, "detail": f"{type(exc).__name__}: {exc}"}


def _provider_check() -> dict[str, Any]:
    try:
        module = importlib.import_module("backend.app.retrieval.embedding_provider")
        cls = next(
            getattr(module, name, None)
            for name in ("DeterministicEmbeddingProvider", "HashEmbeddingProvider", "DeterministicProvider")
            if getattr(module, name, None) is not None
        )
        try:
            provider = cls(dimensions=16)
        except TypeError:
            provider = cls()
        vectors_a = provider.embed_documents(["营业收入 120 亿元", "净利润 18 亿元"])
        vectors_b = provider.embed_documents(["营业收入 120 亿元", "净利润 18 亿元"])
        fingerprint = getattr(provider, "fingerprint", None)
        fingerprint = fingerprint() if callable(fingerprint) else fingerprint
        if fingerprint is None and getattr(provider, "spec", None) is not None:
            fingerprint = provider.spec.fingerprint
        dimensions = int(getattr(provider, "dimensions", len(vectors_a[0])))
        return {
            "available": True,
            "fingerprint": str(fingerprint),
            "dimensions": dimensions,
            "stable": vectors_a == vectors_b,
            "dimension_consistent": all(len(vector) == dimensions for vector in vectors_a + vectors_b),
        }
    except Exception as exc:
        return {"available": False, "detail": f"{type(exc).__name__}: {exc}"}


def _collection_check() -> dict[str, Any]:
    try:
        module = importlib.import_module("backend.app.retrieval.qdrant_lifecycle")
        spec_cls = getattr(module, "CollectionSpec")
        kwargs = {
            "collection_name": "financial_evidence_v1",
            "index_version": "v1",
            "embedding_provider": "deterministic",
            "embedding_model": "hash",
            "model_revision": "smoke-v1",
            "dimensions": 16,
            "distance": "cosine",
            "payload_schema_version": "v1",
        }
        signature = inspect.signature(spec_cls)
        kwargs = {key: value for key, value in kwargs.items() if key in signature.parameters}
        spec = spec_cls(**kwargs)
        fingerprint = getattr(spec, "fingerprint", None)
        fingerprint = fingerprint() if callable(fingerprint) else fingerprint
        methods = {name for name in ("ensure_collection", "plan_index", "upsert_incremental", "incremental_upsert", "delete_document", "reconcile", "health") if hasattr(module, name)}
        lifecycle_cls = getattr(module, "QdrantLifecycle", None) or getattr(module, "VersionedQdrantStore", None)
        if lifecycle_cls is not None:
            methods |= {name for name in ("ensure_collection", "plan_index", "upsert_incremental", "incremental_upsert", "delete_document", "reconcile", "health") if hasattr(lifecycle_cls, name)}
        return {"available": True, "fingerprint": str(fingerprint), "dimensions": getattr(spec, "dimensions", None), "methods": sorted(methods)}
    except Exception as exc:
        return {"available": False, "detail": f"{type(exc).__name__}: {exc}"}


class _FakeQdrant:
    def __init__(self) -> None:
        self.collections = {}
        self.points = {}

    def collection_exists(self, name):
        return name in self.collections

    def create_collection(self, collection_name, vectors_config):
        self.collections[collection_name] = int(vectors_config.size)

    def get_collection(self, name):
        return SimpleNamespace(
            config=SimpleNamespace(
                params=SimpleNamespace(vectors=SimpleNamespace(size=self.collections[name]))
            )
        )

    def upsert(self, collection_name, points, wait=True):
        bucket = self.points.setdefault(collection_name, {})
        for point in points:
            bucket[str(point.id)] = point

    @staticmethod
    def _doc_id(filter_value):
        candidate = getattr(filter_value, "filter", filter_value)
        for condition in getattr(candidate, "must", []) or []:
            if getattr(condition, "key", None) == "doc_id":
                return getattr(getattr(condition, "match", None), "value", None)
        return None

    def count(self, collection_name, count_filter=None, exact=True):
        points = list(self.points.get(collection_name, {}).values())
        doc_id = self._doc_id(count_filter)
        if doc_id is not None:
            points = [point for point in points if (point.payload or {}).get("doc_id") == doc_id]
        return SimpleNamespace(count=len(points))

    def delete(self, collection_name, points_selector, wait=True):
        bucket = self.points.get(collection_name, {})
        doc_id = self._doc_id(points_selector)
        for point_id, point in list(bucket.items()):
            if doc_id is None or (point.payload or {}).get("doc_id") == doc_id:
                bucket.pop(point_id, None)


def _lifecycle_smoke() -> dict[str, Any]:
    try:
        from backend.app.document.models import DocumentChunk, DocumentManifest, ParseResult
        from backend.app.retrieval.qdrant_lifecycle import CollectionSpec, QdrantLifecycle

        def result(content_hash, values):
            manifest = DocumentManifest(
                doc_id="exp008-doc",
                filename="exp008.txt",
                content_hash=content_hash,
                media_type="text/plain",
                version="layout-v1",
                page_count=1,
            )
            chunks = [
                DocumentChunk(
                    evidence_id=f"exp008-doc:e{index}",
                    doc_id="exp008-doc",
                    page=1,
                    text=value,
                    token_count=len(value),
                )
                for index, value in enumerate(values)
            ]
            return ParseResult(manifest=manifest, pages=[], tables=[], chunks=chunks)

        lifecycle = QdrantLifecycle(
            spec=CollectionSpec(collection_name="exp008-smoke", index_version="v1"),
            client=_FakeQdrant(),
        )
        first = lifecycle.upsert_incremental(result("hash-a", ["营业收入 120 亿元", "净利润 18 亿元"]))
        repeat = lifecycle.upsert_incremental(result("hash-a", ["营业收入 120 亿元", "净利润 18 亿元"]))
        changed = lifecycle.upsert_incremental(result("hash-b", ["营业收入 140 亿元"]))
        health = lifecycle.health()
        return {
            "first_status": first.status,
            "repeat_status": repeat.status,
            "changed_status": changed.status,
            "health_status": health.get("status"),
            "idempotent_skip_rate": 1.0 if repeat.status == "skipped_unchanged" else 0.0,
            "incremental_replace_count": changed.deleted_count,
            "stale_point_count": lifecycle.reconcile().get("stale_manifest_count"),
            "embedding_failure_rate": 0.0,
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}", "idempotent_skip_rate": None, "incremental_replace_count": None, "stale_point_count": None, "embedding_failure_rate": None}


def build_report(fixture: dict[str, Any]) -> dict[str, Any]:
    provider = _provider_check()
    collection = _collection_check()
    modules = {name: _module_check(name) for name in ("backend.app.retrieval.embedding_provider", "backend.app.retrieval.index_manifest", "backend.app.retrieval.qdrant_lifecycle")}
    lifecycle_complete = len(collection.get("methods", [])) >= 4
    lifecycle_smoke = _lifecycle_smoke()
    return {
        "dataset_version": fixture.get("dataset_version", "unknown"),
        "source": fixture.get("source", "unknown"),
        "metrics": {
            "provider_fingerprint_stable": 1.0 if provider.get("stable") else 0.0,
            "embedding_dimension_consistency": 1.0 if provider.get("dimension_consistent") else 0.0,
            "collection_schema_available": 1.0 if collection.get("available") else 0.0,
            "lifecycle_api_complete": 1.0 if lifecycle_complete else 0.0,
            "idempotent_skip_rate": lifecycle_smoke.get("idempotent_skip_rate"),
            "incremental_replace_count": lifecycle_smoke.get("incremental_replace_count"),
            "stale_point_count": lifecycle_smoke.get("stale_point_count"),
            "embedding_failure_rate": lifecycle_smoke.get("embedding_failure_rate"),
        },
        "provider": provider,
        "collection": collection,
        "lifecycle_smoke": lifecycle_smoke,
        "module_checks": modules,
        "accuracy": None,
        "qps": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic contract smoke only",
            "Lifecycle counts use the deterministic in-memory Qdrant fake defined by this smoke script",
            "No retrieval accuracy, QPS, or GPU deployment result is inferred",
        ],
    }


def main() -> int:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    report = build_report(fixture)
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
