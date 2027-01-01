"""Append-only registry for model, dataset, reward and adapter artifacts.

The registry stores metadata and immutable fingerprints. Adapter records keep a
URI and checksum instead of model weights so experiment metadata can be
committed safely and replayed on another machine.
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .policy_registry import stable_fingerprint


_ANALYSIS_ONLY_SOURCES = {"weak_label", "official_anchor", "deepseek_review"}
_ARTIFACT_KINDS = {"adapter", "dataset", "reward", "policy", "config", "model"}


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _jsonable(value: Any) -> Any:
    if hasattr(value, "to_dict"):
        return _jsonable(value.to_dict())
    if hasattr(value, "model_dump"):
        try:
            return _jsonable(value.model_dump(mode="json"))
        except TypeError:
            return _jsonable(value.model_dump())
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in sorted(value.items(), key=lambda item: str(item[0]))}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    return value


@dataclass(frozen=True)
class RegistryArtifact:
    """Immutable metadata for one externally stored artifact."""

    artifact_id: str
    kind: str
    version: str
    uri: str = ""
    sha256: str = ""
    size_bytes: int = 0
    base_model: str = ""
    architecture: str = ""
    adapter_type: str = ""
    tokenizer_fingerprint: str = ""
    task_type: str = ""
    source: str = ""
    status: str = "ready"
    lineage: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    analysis_only: bool = False
    created_at: str = ""
    fingerprint: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "artifact_id", _text(self.artifact_id))
        object.__setattr__(self, "kind", _text(self.kind).lower())
        object.__setattr__(self, "version", _text(self.version))
        object.__setattr__(self, "uri", _text(self.uri))
        object.__setattr__(self, "sha256", _text(self.sha256).lower())
        object.__setattr__(self, "size_bytes", max(0, int(self.size_bytes or 0)))
        object.__setattr__(self, "base_model", _text(self.base_model))
        object.__setattr__(self, "architecture", _text(self.architecture))
        object.__setattr__(self, "adapter_type", _text(self.adapter_type))
        object.__setattr__(self, "tokenizer_fingerprint", _text(self.tokenizer_fingerprint))
        object.__setattr__(self, "task_type", _text(self.task_type))
        object.__setattr__(self, "source", _text(self.source).lower())
        object.__setattr__(self, "status", _text(self.status).lower() or "ready")
        object.__setattr__(self, "lineage", list(dict.fromkeys(_text(item) for item in self.lineage if _text(item))))
        object.__setattr__(self, "metadata", dict(self.metadata or {}))
        analysis_only = bool(self.analysis_only or self.source in _ANALYSIS_ONLY_SOURCES)
        object.__setattr__(self, "analysis_only", analysis_only)
        if not self.created_at:
            object.__setattr__(self, "created_at", datetime.now(timezone.utc).isoformat())
        if not self.fingerprint:
            object.__setattr__(self, "fingerprint", stable_fingerprint(self.fingerprint_payload()))

    def fingerprint_payload(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload.pop("created_at", None)
        payload.pop("fingerprint", None)
        return _jsonable(payload)

    @property
    def weight_uri_only(self) -> bool:
        return self.kind == "adapter"

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["weight_uri_only"] = self.weight_uri_only
        return _jsonable(payload)

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "RegistryArtifact":
        names = {field_name for field_name in cls.__dataclass_fields__}
        return cls(**{name: payload[name] for name in names if name in payload})


class ArtifactRegistry:
    """Atomic append-only JSONL registry with idempotent registration."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.records_path = self.root / "artifacts.jsonl"
        self.manifest_path = self.root / "manifest.json"

    def _records(self) -> List[Dict[str, Any]]:
        if not self.records_path.exists():
            return []
        rows: List[Dict[str, Any]] = []
        for line in self.records_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows

    def list_records(self, *, kind: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = self._records()
        if kind:
            rows = [row for row in rows if row.get("kind") == kind]
        return rows

    def get(self, artifact_id: str) -> Optional[Dict[str, Any]]:
        for row in reversed(self._records()):
            if row.get("artifact_id") == artifact_id:
                return row
        return None

    def get_by_kind_version(self, kind: str, version: str) -> Optional[Dict[str, Any]]:
        for row in reversed(self._records()):
            if row.get("kind") == kind and row.get("version") == version:
                return row
        return None

    def register(self, artifact: RegistryArtifact | Mapping[str, Any]) -> Dict[str, Any]:
        instance = artifact if isinstance(artifact, RegistryArtifact) else RegistryArtifact.from_dict(artifact)
        if not instance.artifact_id or not instance.kind or not instance.version:
            raise ValueError("artifact_id, kind and version are required")
        if instance.kind not in _ARTIFACT_KINDS:
            raise ValueError(f"unsupported artifact kind: {instance.kind}")
        existing = self.get(instance.artifact_id)
        if existing:
            if existing.get("fingerprint") != instance.fingerprint:
                raise ValueError(f"artifact id already registered with a different fingerprint: {instance.artifact_id}")
            return dict(existing)
        same_version = self.get_by_kind_version(instance.kind, instance.version)
        if same_version and same_version.get("fingerprint") != instance.fingerprint:
            raise ValueError(f"artifact version already registered with a different fingerprint: {instance.kind}:{instance.version}")
        record = instance.to_dict()
        record["registered_at"] = datetime.now(timezone.utc).isoformat()
        with self.records_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        self.write_manifest()
        return record

    register_artifact = register

    def write_manifest(self) -> Dict[str, Any]:
        records = self._records()
        payload = {
            "artifact_count": len(records),
            "records": records,
            "manifest_fingerprint": stable_fingerprint(records),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        fd, temporary = tempfile.mkstemp(prefix="manifest-", suffix=".json", dir=str(self.root))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(_jsonable(payload), handle, ensure_ascii=False, sort_keys=True, indent=2)
                handle.write("\n")
            os.replace(temporary, self.manifest_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return payload

    def manifest(self) -> Dict[str, Any]:
        if not self.manifest_path.exists():
            return self.write_manifest()
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))


__all__ = ["RegistryArtifact", "ArtifactRegistry"]
