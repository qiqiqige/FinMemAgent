"""Atomic activation, rollback and replay for immutable policy bundles."""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from .policy_registry import stable_fingerprint
from .registry_compatibility import CompatibilityChecker, CompatibilityRequest, replay_artifacts


def _as_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    if hasattr(value, "model_dump"):
        try:
            return dict(value.model_dump(mode="json"))
        except TypeError:
            return dict(value.model_dump())
    if hasattr(value, "__dict__"):
        return {key: item for key, item in vars(value).items() if not key.startswith("_")}
    return {}


class ActivationManager:
    def __init__(self, root: str | Path, *, enabled: Optional[bool] = None, checker: Optional[CompatibilityChecker] = None) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.active_path = self.root / "active_bundle.json"
        self.history_path = self.root / "activation_history.jsonl"
        self.enabled = bool(enabled) if enabled is not None else os.getenv("ENABLE_POLICY_BUNDLE_ACTIVATION", "1") != "0"
        self.checker = checker or CompatibilityChecker()

    def _atomic_write(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        fd, temp_name = tempfile.mkstemp(prefix="active-bundle-", suffix=".json", dir=str(self.root))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(dict(payload), handle, ensure_ascii=False, sort_keys=True)
            os.replace(temp_name, self.active_path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
        return dict(payload)

    def active(self) -> Optional[Dict[str, Any]]:
        if not self.active_path.exists():
            return None
        return json.loads(self.active_path.read_text(encoding="utf-8"))

    get_active = active

    def activate(
        self,
        bundle: Any,
        *,
        request: CompatibilityRequest | Mapping[str, Any] | None = None,
        artifacts: Optional[Mapping[str, Any]] = None,
        force: bool = False,
        reason: str = "",
    ) -> Dict[str, Any]:
        payload = _as_dict(bundle)
        bundle_id = str(payload.get("bundle_id") or payload.get("policy_id") or payload.get("version") or "")
        if not bundle_id:
            raise ValueError("bundle_id is required")
        report = self.checker.check(payload, request=request, artifacts=artifacts)
        if not report.compatible and not force:
            raise ValueError("incompatible policy bundle: " + ",".join(report.reasons))
        if not self.enabled and not force:
            raise RuntimeError("policy bundle activation is disabled")
        previous = self.active()
        history = list(previous.get("history", [])) if previous else []
        if previous and previous.get("bundle_id"):
            history.append(previous["bundle_id"])
        result = {
            "bundle_id": bundle_id,
            "fingerprint": str(payload.get("fingerprint") or stable_fingerprint(payload)),
            "bundle": payload,
            "previous_bundle_id": previous.get("bundle_id") if previous else None,
            "history": history,
            "compatibility": report.to_dict(),
            "reason": reason,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._atomic_write(result)
        with self.history_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"event": "activate", **result}, ensure_ascii=False, sort_keys=True) + "\n")
        return result

    def rollback(self, bundle_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        current = self.active()
        if current is None:
            return None
        history = list(current.get("history", []))
        target = bundle_id or (history.pop() if history else None)
        if not target:
            raise KeyError("no rollback target")
        known = self._history_bundles()
        target_payload = known.get(target)
        if target_payload is None:
            raise KeyError(f"unknown rollback bundle_id: {target}")
        result = self._atomic_write({
            "bundle_id": target,
            "fingerprint": target_payload.get("fingerprint", ""),
            "bundle": target_payload.get("bundle", {}),
            "previous_bundle_id": current.get("bundle_id"),
            "history": history,
            "compatibility": target_payload.get("compatibility", {}),
            "reason": "rollback",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        with self.history_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"event": "rollback", **result}, ensure_ascii=False, sort_keys=True) + "\n")
        return result

    def _history_bundles(self) -> Dict[str, Dict[str, Any]]:
        rows: Dict[str, Dict[str, Any]] = {}
        if self.history_path.exists():
            for line in self.history_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    item = json.loads(line)
                    if item.get("bundle_id"):
                        rows[item["bundle_id"]] = item
        active = self.active()
        if active and active.get("bundle_id"):
            rows[active["bundle_id"]] = active
        return rows

    def replay(self, snapshot: Mapping[str, Any], artifacts: Mapping[str, Any]) -> Dict[str, Any]:
        return replay_artifacts(snapshot, artifacts)


__all__ = ["ActivationManager"]
