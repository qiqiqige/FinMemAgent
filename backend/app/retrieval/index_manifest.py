"""Persistent, idempotent manifest for versioned document indexing."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from backend.app.retrieval.embedding_provider import EmbeddingSpec

INDEX_STATUSES = {"planned", "running", "succeeded", "failed", "stale"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def stable_record_id(doc_id: str, content_hash: str, embedding_fingerprint: str) -> str:
    raw = "|".join((str(doc_id), str(content_hash), str(embedding_fingerprint))).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


@dataclass
class IndexRecord:
    doc_id: str
    content_hash: str
    parser_version: str
    embedding_fingerprint: str
    chunk_count: int = 0
    upserted_count: int = 0
    deleted_count: int = 0
    status: str = "planned"
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    error: Optional[str] = None
    index_version: str = "v1"
    record_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in INDEX_STATUSES:
            raise ValueError("unsupported index status: " + self.status)
        if not self.record_id:
            self.record_id = stable_record_id(self.doc_id, self.content_hash, self.embedding_fingerprint)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "IndexRecord":
        values = dict(payload)
        known = {item.name for item in fields(cls)}
        extras = {key: values.pop(key) for key in list(values) if key not in known}
        values.pop("created_at", None)
        if extras:
            metadata = dict(values.get("metadata") or {})
            metadata.setdefault("legacy_fields", {}).update(extras)
            values["metadata"] = metadata
        return cls(**values)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class IndexPlan:
    action: str
    reason: str
    record_id: str
    previous: Optional[IndexRecord] = None


class IndexManifestStore:
    """Append-only JSONL manifest with latest-record lookup and atomic snapshots."""

    def __init__(self, path: str | Path = "runtime/index-manifest.jsonl") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _records(self) -> List[IndexRecord]:
        if not self.path.exists():
            return []
        records: List[IndexRecord] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                records.append(IndexRecord.from_dict(json.loads(line)))
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
        return records

    def records(self) -> List[IndexRecord]:
        return self._records()

    def values(self) -> List[Dict[str, Any]]:
        return [record.to_dict() for record in self._records()]

    def latest(self, doc_id: str, *, embedding_fingerprint: Optional[str] = None) -> Optional[IndexRecord]:
        candidates = [record for record in self._records() if record.doc_id == doc_id]
        if embedding_fingerprint is not None:
            candidates = [record for record in candidates if record.embedding_fingerprint == embedding_fingerprint]
        return candidates[-1] if candidates else None

    def successful(self, doc_id: str, content_hash: str, embedding_fingerprint: str) -> Optional[IndexRecord]:
        candidates = [
            record
            for record in self._records()
            if record.doc_id == doc_id
            and record.content_hash == content_hash
            and record.embedding_fingerprint == embedding_fingerprint
            and record.status == "succeeded"
        ]
        return candidates[-1] if candidates else None

    def get(self, doc_id: str, embedding_fingerprint: Optional[str] = None) -> Optional[Dict[str, Any]]:
        record = self.latest(doc_id, embedding_fingerprint=embedding_fingerprint)
        return record.to_dict() if record else None

    def append(self, record: IndexRecord) -> IndexRecord:
        record.__post_init__()
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return record

    def put(self, record: Any) -> Dict[str, Any]:
        value = record if isinstance(record, IndexRecord) else IndexRecord.from_dict(dict(record))
        self.append(value)
        return value.to_dict()

    upsert = put
    save = put

    def update(self, record: IndexRecord, *, status: Optional[str] = None, **changes: Any) -> IndexRecord:
        payload = record.to_dict()
        if status is not None:
            payload["status"] = status
        payload.update(changes)
        updated = IndexRecord.from_dict(payload)
        return self.append(updated)

    def plan(
        self,
        *,
        doc_id: str,
        content_hash: str,
        parser_version: str,
        embedding: EmbeddingSpec,
        index_version: str = "v1",
        chunk_count: int = 0,
    ) -> IndexPlan:
        fingerprint = embedding.fingerprint
        previous = self.latest(doc_id)
        existing = self.successful(doc_id, content_hash, fingerprint)
        record_id = stable_record_id(doc_id, content_hash, fingerprint)
        if existing is not None:
            return IndexPlan("skip", "unchanged_content_and_embedding", record_id, existing)
        if previous is not None and previous.embedding_fingerprint != fingerprint:
            reason = "embedding_fingerprint_changed"
            action = "new_collection"
        elif previous is not None and previous.content_hash != content_hash:
            reason = "document_content_changed"
            action = "replace_document"
        else:
            reason = "new_document"
            action = "index_document"
        planned = IndexRecord(
            doc_id=doc_id,
            content_hash=content_hash,
            parser_version=parser_version,
            embedding_fingerprint=fingerprint,
            chunk_count=chunk_count,
            index_version=index_version,
            status="planned",
            metadata={"embedding": embedding.as_dict()},
        )
        self.append(planned)
        return IndexPlan(action, reason, record_id, previous)

    def counts(self) -> Dict[str, int]:
        result = {status: 0 for status in sorted(INDEX_STATUSES)}
        for record in self._records():
            result[record.status] = result.get(record.status, 0) + 1
        return result

    def remove_document(self, doc_id: str) -> int:
        records = [record for record in self._records() if record.doc_id != doc_id]
        self._rewrite(records)
        return len(records)

    def delete(self, doc_id: str, embedding_fingerprint: Optional[str] = None) -> int:
        records = self._records()
        kept = [
            record
            for record in records
            if record.doc_id != doc_id
            or (embedding_fingerprint is not None and record.embedding_fingerprint != embedding_fingerprint)
        ]
        removed = len(records) - len(kept)
        self._rewrite(kept)
        return removed

    def _rewrite(self, records: Iterable[IndexRecord]) -> None:
        payload = "".join(json.dumps(record.to_dict(), ensure_ascii=False, sort_keys=True) + "\n" for record in records)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(self.path.parent), delete=False) as stream:
            stream.write(payload)
            temporary = Path(stream.name)
        temporary.replace(self.path)


__all__ = ["IndexRecord", "IndexPlan", "IndexManifestStore", "stable_record_id", "utc_now"]
