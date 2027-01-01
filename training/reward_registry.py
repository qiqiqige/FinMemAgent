"""Append-only reward-version registry for offline GRPO replay."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .policy_registry import stable_fingerprint


@dataclass(frozen=True)
class RewardVersion:
    reward_id: str
    policy_version: str = ""
    data_version: str = ""
    config: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def __post_init__(self) -> None:
        if not self.created_at:
            object.__setattr__(self, "created_at", datetime.now(timezone.utc).isoformat())

    @property
    def fingerprint(self) -> str:
        return stable_fingerprint({
            "reward_id": self.reward_id,
            "policy_version": self.policy_version,
            "data_version": self.data_version,
            "config": self.config,
        })

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self) | {"fingerprint": self.fingerprint}

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "RewardVersion":
        fields = {key: payload[key] for key in ("reward_id", "policy_version", "data_version", "config", "created_at") if key in payload}
        return cls(**fields)


class RewardRegistry:
    """Store reward versions as immutable records with an atomic active pointer."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.records_path = self.root / "reward_registry.jsonl"
        self.active_path = self.root / "active_reward.json"

    def _append(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        payload = dict(record)
        payload.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        with self.records_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        return payload

    def register(self, reward: RewardVersion | Mapping[str, Any]) -> Dict[str, Any]:
        instance = reward if isinstance(reward, RewardVersion) else RewardVersion.from_dict(reward)
        payload = instance.to_dict()
        payload.update({"kind": "reward", "reward_id": instance.reward_id, "version": instance.reward_id})
        return self._append(payload)

    register_reward = register

    def list_records(self) -> List[Dict[str, Any]]:
        if not self.records_path.exists():
            return []
        return [json.loads(line) for line in self.records_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def get(self, reward_id: str) -> Optional[Dict[str, Any]]:
        for row in reversed(self.list_records()):
            if row.get("reward_id") == reward_id or row.get("version") == reward_id:
                return row
        return None

    def _write_active(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        fd, temporary = tempfile.mkstemp(prefix="active-reward-", suffix=".json", dir=str(self.root))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(dict(payload), handle, ensure_ascii=False, sort_keys=True)
            os.replace(temporary, self.active_path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return dict(payload)

    def activate(self, reward_id: str) -> Dict[str, Any]:
        row = self.get(reward_id)
        if row is None:
            raise KeyError(f"unknown reward_id: {reward_id}")
        current = self.active()
        history = list(current.get("history", [])) if current else []
        if current and current.get("reward_id"):
            history.append(current["reward_id"])
        return self._write_active({
            "reward_id": reward_id,
            "fingerprint": row.get("fingerprint", ""),
            "history": history,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })

    set_active = activate

    def active(self) -> Optional[Dict[str, Any]]:
        if not self.active_path.exists():
            return None
        return json.loads(self.active_path.read_text(encoding="utf-8"))

    get_active = active

    def rollback(self, reward_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        current = self.active()
        if current is None:
            return None
        history = list(current.get("history", []))
        target = reward_id or (history.pop() if history else None)
        if not target or self.get(target) is None:
            raise KeyError(f"unknown rollback reward_id: {target}")
        row = self.get(target)
        return self._write_active({
            "reward_id": target,
            "fingerprint": row.get("fingerprint", ""),
            "history": history,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })


__all__ = ["RewardVersion", "RewardRegistry"]
