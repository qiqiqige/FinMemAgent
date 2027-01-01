"""Append-only registry for policy, data, reward and configuration versions."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional


def _jsonable(value: Any) -> Any:
    if hasattr(value, "to_dict"):
        return _jsonable(value.to_dict())
    if hasattr(value, "model_dump"):
        try:
            return _jsonable(value.model_dump(mode="json"))
        except TypeError:
            return _jsonable(value.model_dump())
    if hasattr(value, "__dict__"):
        return {key: _jsonable(item) for key, item in vars(value).items() if not key.startswith("_")}
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in sorted(value.items(), key=lambda item: str(item[0]))}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    return value


def stable_fingerprint(value: Any) -> str:
    payload = json.dumps(_jsonable(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class PolicyVersion:
    policy_id: str
    base_model: str
    adapter: str = ""
    algorithm: str = "dpo"
    data_version: str = ""
    reward_version: str = ""
    config_hash: str = ""
    created_at: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.created_at:
            object.__setattr__(self, "created_at", datetime.now(timezone.utc).isoformat())
        if not self.config_hash:
            object.__setattr__(self, "config_hash", stable_fingerprint({"base_model": self.base_model, "adapter": self.adapter, "algorithm": self.algorithm, "data_version": self.data_version, "reward_version": self.reward_version, "metadata": self.metadata}))

    @property
    def fingerprint(self) -> str:
        return stable_fingerprint(asdict(self))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self) | {"fingerprint": self.fingerprint}

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "PolicyVersion":
        fields = {key: payload[key] for key in ("policy_id", "base_model", "adapter", "algorithm", "data_version", "reward_version", "config_hash", "created_at", "metadata") if key in payload}
        return cls(**fields)


class PolicyRegistry:
    """A small local registry with append-only records and an atomic active pointer."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.records_path = self.root / "registry.jsonl"
        self.active_path = self.root / "active.json"

    def _append(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        payload = dict(record)
        payload.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        payload.setdefault("fingerprint", stable_fingerprint({key: value for key, value in payload.items() if key not in {"created_at", "fingerprint"}}))
        with self.records_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(_jsonable(payload), ensure_ascii=False, sort_keys=True) + "\n")
        return payload

    def register_artifact(self, kind: str, payload: Mapping[str, Any], *, version: str = "") -> Dict[str, Any]:
        if not kind:
            raise ValueError("kind is required")
        record = {"kind": str(kind), "version": str(version or ""), "payload": _jsonable(payload)}
        record["artifact_id"] = f"{kind}:{stable_fingerprint(record)[:16]}"
        return self._append(record)

    def register_policy(self, policy: PolicyVersion | Mapping[str, Any]) -> Dict[str, Any]:
        instance = policy if isinstance(policy, PolicyVersion) else PolicyVersion.from_dict(policy)
        record = {"kind": "policy", "policy_id": instance.policy_id, "version": instance.policy_id, "payload": instance.to_dict(), "fingerprint": instance.fingerprint}
        return self._append(record)

    def register_data(self, payload: Mapping[str, Any], *, version: str = "") -> Dict[str, Any]:
        return self.register_artifact("data", payload, version=version)

    def register_reward(self, payload: Mapping[str, Any], *, version: str = "") -> Dict[str, Any]:
        return self.register_artifact("reward", payload, version=version)

    def register_config(self, payload: Mapping[str, Any], *, version: str = "") -> Dict[str, Any]:
        return self.register_artifact("config", payload, version=version)

    def list_records(self, *, kind: Optional[str] = None) -> List[Dict[str, Any]]:
        if not self.records_path.exists():
            return []
        rows: List[Dict[str, Any]] = []
        for line in self.records_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if kind is None or row.get("kind") == kind:
                rows.append(row)
        return rows

    def get_policy(self, policy_id: str) -> Optional[Dict[str, Any]]:
        for row in reversed(self.list_records(kind="policy")):
            if row.get("policy_id") == policy_id or row.get("version") == policy_id:
                return row
        return None

    def _write_active(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        self.active_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix="active-", suffix=".json", dir=str(self.active_path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(_jsonable(payload), handle, ensure_ascii=False, sort_keys=True)
            os.replace(temp_name, self.active_path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
        return dict(payload)

    def activate(self, policy_id: str) -> Dict[str, Any]:
        row = self.get_policy(policy_id)
        if row is None:
            raise KeyError(f"unknown policy_id: {policy_id}")
        history = []
        if self.active_path.exists():
            current = json.loads(self.active_path.read_text(encoding="utf-8"))
            history = list(current.get("history", []))
            if current.get("policy_id"):
                history.append(current["policy_id"])
        return self._write_active({"policy_id": policy_id, "fingerprint": row.get("fingerprint", ""), "history": history, "updated_at": datetime.now(timezone.utc).isoformat()})

    set_active = activate

    def active(self) -> Optional[Dict[str, Any]]:
        if not self.active_path.exists():
            return None
        return json.loads(self.active_path.read_text(encoding="utf-8"))

    get_active = active

    def rollback(self, policy_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        current = self.active()
        if current is None:
            return None
        target = policy_id
        if target is None:
            history = list(current.get("history", []))
            target = history[-1] if history else None
            if target:
                history = history[:-1]
            else:
                history = []
        else:
            history = [item for item in current.get("history", []) if item != target]
        if not target or self.get_policy(target) is None:
            raise KeyError(f"unknown rollback policy_id: {target}")
        row = self.get_policy(target)
        return self._write_active({"policy_id": target, "fingerprint": row.get("fingerprint", ""), "history": history, "updated_at": datetime.now(timezone.utc).isoformat()})


__all__ = ["PolicyVersion", "PolicyRegistry", "stable_fingerprint"]
