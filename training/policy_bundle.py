"""Immutable policy bundle contracts built from registered artifacts."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from .artifact_registry import ArtifactRegistry, RegistryArtifact
from .policy_registry import stable_fingerprint


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


@dataclass(frozen=True)
class PolicyBundle:
    bundle_id: str
    policy_version: str
    base_model: str
    adapter_artifact_id: str = ""
    data_artifact_id: str = ""
    reward_artifact_id: str = ""
    config_fingerprint: str = ""
    tokenizer_fingerprint: str = ""
    architecture: str = ""
    task_type: str = ""
    runtime_constraints: Dict[str, Any] = field(default_factory=dict)
    creator: str = ""
    created_at: str = ""
    fingerprint: str = ""

    def __post_init__(self) -> None:
        for name in ("bundle_id", "policy_version", "base_model", "adapter_artifact_id", "data_artifact_id", "reward_artifact_id", "config_fingerprint", "tokenizer_fingerprint", "architecture", "task_type", "creator"):
            object.__setattr__(self, name, _text(getattr(self, name)))
        object.__setattr__(self, "runtime_constraints", dict(self.runtime_constraints or {}))
        if not self.created_at:
            object.__setattr__(self, "created_at", datetime.now(timezone.utc).isoformat())
        if not self.fingerprint:
            object.__setattr__(self, "fingerprint", stable_fingerprint(self.fingerprint_payload()))

    def fingerprint_payload(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload.pop("created_at", None)
        payload.pop("fingerprint", None)
        return payload

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self) | {"fingerprint": self.fingerprint}

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "PolicyBundle":
        names = {field_name for field_name in cls.__dataclass_fields__}
        return cls(**{name: payload[name] for name in names if name in payload})


class PolicyBundleBuilder:
    """Build a bundle only from artifacts already present in an ArtifactRegistry."""

    def __init__(self, registry: ArtifactRegistry) -> None:
        self.registry = registry

    def _artifact(self, artifact_id: str, *, required: bool = False) -> Optional[RegistryArtifact]:
        if not artifact_id:
            if required:
                raise ValueError("required artifact id is missing")
            return None
        row = self.registry.get(artifact_id)
        if row is None:
            raise KeyError(f"unknown artifact: {artifact_id}")
        return RegistryArtifact.from_dict(row)

    def build(
        self,
        *,
        bundle_id: str,
        policy_version: str,
        base_model: str,
        adapter_artifact_id: str = "",
        data_artifact_id: str = "",
        reward_artifact_id: str = "",
        config_fingerprint: str = "",
        tokenizer_fingerprint: str = "",
        architecture: str = "",
        task_type: str = "",
        runtime_constraints: Optional[Mapping[str, Any]] = None,
        creator: str = "",
    ) -> PolicyBundle:
        adapter = self._artifact(adapter_artifact_id, required=bool(adapter_artifact_id))
        data = self._artifact(data_artifact_id, required=bool(data_artifact_id))
        reward = self._artifact(reward_artifact_id, required=bool(reward_artifact_id))
        if adapter and adapter.kind != "adapter":
            raise ValueError("adapter_artifact_id must reference kind=adapter")
        if data and data.kind != "dataset":
            raise ValueError("data_artifact_id must reference kind=dataset")
        if reward and reward.kind != "reward":
            raise ValueError("reward_artifact_id must reference kind=reward")
        for artifact in (adapter, data, reward):
            if artifact and artifact.analysis_only:
                raise ValueError(f"analysis-only artifact cannot be activated: {artifact.artifact_id}")
        if adapter and adapter.base_model and adapter.base_model != base_model:
            raise ValueError("adapter base_model does not match bundle base_model")
        if adapter and tokenizer_fingerprint and adapter.tokenizer_fingerprint and adapter.tokenizer_fingerprint != tokenizer_fingerprint:
            raise ValueError("adapter tokenizer fingerprint does not match bundle tokenizer")
        return PolicyBundle(
            bundle_id=bundle_id,
            policy_version=policy_version,
            base_model=base_model,
            adapter_artifact_id=adapter_artifact_id,
            data_artifact_id=data_artifact_id,
            reward_artifact_id=reward_artifact_id,
            config_fingerprint=config_fingerprint,
            tokenizer_fingerprint=tokenizer_fingerprint,
            architecture=architecture,
            task_type=task_type,
            runtime_constraints=dict(runtime_constraints or {}),
            creator=creator,
        )


class PolicyBundleStore:
    """Append-only bundle records with an atomic active pointer."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.records_path = self.root / "bundles.jsonl"
        self.active_path = self.root / "active_bundle.json"

    def list(self) -> list[Dict[str, Any]]:
        if not self.records_path.exists():
            return []
        return [json.loads(line) for line in self.records_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def register(self, bundle: PolicyBundle | Mapping[str, Any]) -> Dict[str, Any]:
        instance = bundle if isinstance(bundle, PolicyBundle) else PolicyBundle.from_dict(bundle)
        for row in self.list():
            if row.get("bundle_id") == instance.bundle_id:
                if row.get("fingerprint") != instance.fingerprint:
                    raise ValueError(f"bundle id already registered with a different fingerprint: {instance.bundle_id}")
                return row
        payload = instance.to_dict() | {"registered_at": datetime.now(timezone.utc).isoformat()}
        with self.records_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
        return payload

    def get(self, bundle_id: str) -> Optional[Dict[str, Any]]:
        for row in reversed(self.list()):
            if row.get("bundle_id") == bundle_id:
                return row
        return None


__all__ = ["PolicyBundle", "PolicyBundleBuilder", "PolicyBundleStore"]
