"""Dry-run friendly release pointer and rollback manager."""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional


def _as_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    for method in ("to_dict", "model_dump"):
        if hasattr(value, method):
            result = getattr(value, method)()
            if isinstance(result, Mapping):
                return dict(result)
    if hasattr(value, "__dict__"):
        return {key: item for key, item in vars(value).items() if not key.startswith("_")}
    return {}


def _fingerprint(payload: Mapping[str, Any]) -> str:
    import hashlib

    canonical = json.dumps(dict(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ReleasePointerError(RuntimeError):
    pass


class ReleasePointerManager:
    """Append-only release history with an atomic active pointer."""

    def __init__(self, root: str | Path, *, enabled: Optional[bool] = None) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.active_path = self.root / "active_release.json"
        self.history_path = self.root / "release_history.jsonl"
        self.enabled = bool(enabled) if enabled is not None else os.getenv("RELEASE_ACTIVATION_ENABLED", "1") != "0"

    def active(self) -> Optional[Dict[str, Any]]:
        if not self.active_path.exists():
            return None
        return json.loads(self.active_path.read_text(encoding="utf-8"))

    get_active = active

    def history(self) -> List[Dict[str, Any]]:
        if not self.history_path.exists():
            return []
        return [json.loads(line) for line in self.history_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _write_active(self, payload: Mapping[str, Any]) -> None:
        fd, temp_name = tempfile.mkstemp(prefix="active-release-", suffix=".json", dir=str(self.root))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(dict(payload), handle, ensure_ascii=False, sort_keys=True)
            os.replace(temp_name, self.active_path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    def _append(self, event: Mapping[str, Any]) -> None:
        with self.history_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(dict(event), ensure_ascii=False, sort_keys=True) + "\n")

    def activate(
        self,
        manifest: Any,
        *,
        environment: str = "staging",
        health_ok: bool = True,
        dry_run: bool = True,
        reason: str = "",
    ) -> Dict[str, Any]:
        payload = _as_dict(manifest)
        release_id = str(payload.get("release_id") or payload.get("git_sha") or payload.get("version") or "").strip()
        image_ref = str(payload.get("image_ref") or payload.get("image") or "").strip()
        if not release_id:
            raise ReleasePointerError("release_id_missing")
        if not image_ref:
            raise ReleasePointerError("image_ref_missing")
        if not health_ok:
            raise ReleasePointerError("health_gate_failed")
        if not self.enabled and not dry_run:
            raise ReleasePointerError("release_activation_disabled")
        current = self.active()
        result = {
            "event": "activate",
            "release_id": release_id,
            "environment": environment,
            "manifest": payload,
            "fingerprint": str(payload.get("fingerprint") or _fingerprint(payload)),
            "previous_release_id": current.get("release_id") if current else None,
            "reason": reason,
            "dry_run": bool(dry_run),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if not dry_run:
            self._write_active(result)
            self._append(result)
        return result

    def rollback(self, target_release_id: Optional[str] = None, *, dry_run: bool = True, reason: str = "rollback") -> Dict[str, Any]:
        current = self.active()
        rows = self.history()
        target = target_release_id
        if target is None:
            previous = [row for row in rows if row.get("release_id") != (current or {}).get("release_id")]
            target = previous[-1].get("release_id") if previous else None
        if not target:
            raise ReleasePointerError("rollback_target_missing")
        candidates = [row for row in rows if row.get("release_id") == target]
        if not candidates:
            raise ReleasePointerError("rollback_target_unknown")
        selected = candidates[-1]
        result = {
            "event": "rollback",
            "release_id": target,
            "environment": selected.get("environment", ""),
            "manifest": selected.get("manifest", {}),
            "fingerprint": selected.get("fingerprint", ""),
            "previous_release_id": current.get("release_id") if current else None,
            "reason": reason,
            "dry_run": bool(dry_run),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if not dry_run:
            self._write_active(result)
            self._append(result)
        return result


RollbackManager = ReleasePointerManager

__all__ = ["ReleasePointerError", "ReleasePointerManager", "RollbackManager"]
