from __future__ import annotations

from types import SimpleNamespace

from backend.app.document.models import DocumentChunk, DocumentManifest, ParseResult
from backend.app.retrieval.qdrant_lifecycle import (
    CollectionSpec,
    IndexManifestStore,
    QdrantLifecycle,
)


class FakeQdrant:
    def __init__(self):
        self.collections = {}
        self.points = {}

    def collection_exists(self, name):
        return name in self.collections

    def create_collection(self, collection_name, vectors_config):
        self.collections[collection_name] = int(vectors_config.size)

    def get_collection(self, name):
        size = self.collections[name]
        return SimpleNamespace(
            config=SimpleNamespace(params=SimpleNamespace(vectors=SimpleNamespace(size=size)))
        )

    def upsert(self, collection_name, points, wait=True):
        bucket = self.points.setdefault(collection_name, {})
        for point in points:
            bucket[str(point.id)] = point

    def _filter_doc(self, filter_value):
        candidate = getattr(filter_value, "filter", filter_value)
        for condition in getattr(candidate, "must", []) or []:
            if getattr(condition, "key", None) == "doc_id":
                match = getattr(condition, "match", None)
                return getattr(match, "value", None)
        return None

    def count(self, collection_name, count_filter=None, exact=True):
        points = list(self.points.get(collection_name, {}).values())
        doc_id = self._filter_doc(count_filter)
        if doc_id is not None:
            points = [point for point in points if (point.payload or {}).get("doc_id") == doc_id]
        return SimpleNamespace(count=len(points))

    def delete(self, collection_name, points_selector, wait=True):
        bucket = self.points.get(collection_name, {})
        doc_id = self._filter_doc(points_selector)
        if doc_id is None:
            bucket.clear()
        else:
            for point_id, point in list(bucket.items()):
                if (point.payload or {}).get("doc_id") == doc_id:
                    bucket.pop(point_id, None)


def _result(doc_id: str, content_hash: str, values: list[str]) -> ParseResult:
    manifest = DocumentManifest(
        doc_id=doc_id,
        filename=f"{doc_id}.txt",
        content_hash=content_hash,
        media_type="text/plain",
        version="layout-v1",
        page_count=1,
    )
    chunks = [
        DocumentChunk(
            evidence_id=f"{doc_id}:e{index}",
            doc_id=doc_id,
            page=1,
            text=value,
            token_count=len(value),
        )
        for index, value in enumerate(values)
    ]
    return ParseResult(manifest=manifest, pages=[], tables=[], chunks=chunks)


def _lifecycle(provider=None):
    spec = CollectionSpec(
        collection_name="financial_evidence_exp008",
        index_version="exp008-v1",
        embedding_provider="deterministic",
        embedding_model="hashing",
        model_revision="smoke",
        dimensions=64,
    )
    return QdrantLifecycle(
        spec=spec,
        provider=provider,
        client=FakeQdrant(),
        manifest_store=IndexManifestStore(),
    )


def test_incremental_index_is_idempotent_and_replaces_changed_content():
    lifecycle = _lifecycle()
    first = _result("doc-a", "hash-a", ["营业收入 120 亿元", "净利润 18 亿元"])
    initial = lifecycle.upsert_incremental(first)
    assert initial.status == "succeeded"
    assert initial.upserted_count == 2

    repeated = lifecycle.upsert_incremental(first)
    assert repeated.status == "skipped_unchanged"
    assert repeated.upserted_count == 0

    changed = _result("doc-a", "hash-b", ["营业收入 140 亿元"])
    replaced = lifecycle.upsert_incremental(changed)
    assert replaced.status == "succeeded"
    assert replaced.deleted_count == 2
    assert replaced.upserted_count == 1


def test_delete_and_reconcile_report_manifest_and_points():
    lifecycle = _lifecycle()
    lifecycle.upsert_incremental(_result("doc-a", "hash-a", ["营业收入 120 亿元"]))
    lifecycle.upsert_incremental(_result("doc-b", "hash-b", ["净利润 18 亿元"]))
    deleted = lifecycle.delete_document("doc-a")
    assert deleted["status"] == "succeeded"
    assert deleted["deleted_count"] == 1
    report = lifecycle.reconcile()
    assert report["status"] == "clean"
    assert report["points_count"] == 1


def test_embedding_failure_is_recorded_as_failed_result():
    class FailingProvider:
        provider_name = "test"
        model_name = "failure"
        model_revision = "v1"

        def embed_documents(self, texts):
            raise RuntimeError("embedding unavailable")

    lifecycle = _lifecycle(FailingProvider())
    result = lifecycle.upsert_incremental(_result("doc-a", "hash-a", ["营业收入 120 亿元"]))
    assert result.status == "failed"
    assert "embedding unavailable" in (result.error or "")
    assert result.failure_ranges


def test_health_exposes_schema_and_manifest_statuses():
    lifecycle = _lifecycle()
    lifecycle.upsert_incremental(_result("doc-a", "hash-a", ["营业收入 120 亿元"]))
    health = lifecycle.health()
    assert health["ok"] is True
    assert health["collection"] == "financial_evidence_exp008"
    assert health["spec"]["embedding_fingerprint"]
    assert health["manifest_status_counts"]["succeeded"] == 1

def test_embedding_spec_fingerprint_and_manifest_plan(tmp_path):
    from backend.app.retrieval.embedding_provider import DeterministicEmbeddingProvider
    from backend.app.retrieval.index_manifest import IndexManifestStore

    provider = DeterministicEmbeddingProvider(dimensions=16, model_revision="smoke-v1")
    assert provider.embed_documents(["营业收入 120 亿元"]) == provider.embed_documents(["营业收入 120 亿元"])
    assert len(provider.embed_query("净利润")) == 16
    assert provider.spec.fingerprint

    manifest = IndexManifestStore(tmp_path / "manifest.jsonl")
    first = manifest.plan(
        doc_id="doc-a",
        content_hash="hash-a",
        parser_version="layout-v1",
        embedding=provider.spec,
        chunk_count=1,
    )
    assert first.action == "index_document"
    manifest.update(first.previous or manifest.latest("doc-a"), status="succeeded", upserted_count=1)
    repeat = manifest.plan(
        doc_id="doc-a",
        content_hash="hash-a",
        parser_version="layout-v1",
        embedding=provider.spec,
        chunk_count=1,
    )
    assert repeat.action == "skip"


def test_embedding_provider_rejects_dimension_mismatch():
    from backend.app.retrieval.embedding_provider import CallableEmbeddingProvider

    provider = CallableEmbeddingProvider(lambda texts: [[1.0, 2.0] for _ in texts], dimensions=3)
    try:
        provider.embed_documents(["bad vector"])
    except ValueError as exc:
        assert "dimension" in str(exc)
    else:
        raise AssertionError("dimension mismatch should be rejected")
