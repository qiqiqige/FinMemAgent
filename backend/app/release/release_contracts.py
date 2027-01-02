"""Release manifest, health gate and pointer rollback contracts."""
from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

from .staging_config import StagingConfig


def stable_fingerprint(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ReleaseManifest:
    git_sha: str
    image_ref: str
    schema_version: str
    config_fingerprint: str
    artifact_versions: dict[str, str] = field(default_factory=dict)
    ci_checks_passed: bool = False
    created_at: str = ""
    fingerprint: str = ""

    def __post_init__(self) -> None:
        if not self.created_at:
            object.__setattr__(self, "created_at", datetime.now(timezone.utc).isoformat())
        if not self.fingerprint:
            object.__setattr__(self, "fingerprint", stable_fingerprint(self.fingerprint_payload()))

    def fingerprint_payload(self) -> dict[str, Any]:
        payload = asdict(self)
        payload.pop("created_at", None)
        payload.pop("fingerprint", None)
        return payload

    @property
    def immutable_image(self) -> bool:
        ref = self.image_ref.strip().lower()
        return "@sha256:" in ref or (":" in ref.rsplit("/", 1)[-1] and not ref.endswith(":latest"))

    @property
    def ready(self) -> bool:
        return bool(self.git_sha and self.image_ref and self.schema_version and self.config_fingerprint and self.ci_checks_passed and self.immutable_image)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"immutable_image": self.immutable_image, "ready": self.ready}


@dataclass(frozen=True)
class HealthReport:
    service: str
    healthy: bool
    status_code: int = 0
    reason: str = ""


@dataclass(frozen=True)
class DeployPlan:
    environment: str
    manifest: ReleaseManifest
    config: StagingConfig
    health_checks: tuple[HealthReport, ...] = ()
    migration_ready: bool = True

    def preflight(self) -> list[str]:
        reasons = []
        if not self.manifest.ready:
            reasons.append("manifest_not_ready")
        reasons.extend(self.config.validate(production=self.environment.lower() in {"prod", "production"}))
        if not self.migration_ready:
            reasons.append("migration_not_ready")
        for check in self.health_checks:
            if not check.healthy:
                reasons.append(f"health_failed:{check.service}")
        return list(dict.fromkeys(reasons))


class HealthGate:
    def check(self, checks: list[HealthReport] | tuple[HealthReport, ...]) -> tuple[bool, list[str]]:
        reasons = [f"health_failed:{check.service}" for check in checks if not check.healthy]
        return not reasons, reasons


@dataclass(frozen=True)
class RollbackResult:
    changed: bool
    current_fingerprint: str = ""
    previous_fingerprint: str = ""
    dry_run: bool = True
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RollbackManager:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.history_path = self.path.with_name(self.path.stem + "-history.jsonl")

    def active(self) -> Optional[dict[str, Any]]:
        if not self.path.exists():
            return None
        return json.loads(self.path.read_text(encoding="utf-8"))

    def activate(self, manifest: ReleaseManifest, *, dry_run: bool = True) -> RollbackResult:
        current = self.active()
        previous_fingerprint = str(current.get("fingerprint", "")) if current else ""
        result = RollbackResult(True, manifest.fingerprint, previous_fingerprint, dry_run, "activate")
        if not dry_run:
            payload = manifest.to_dict()
            with self.path.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, sort_keys=True)
            with self.history_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
        return result

    def rollback(self, *, dry_run: bool = True) -> RollbackResult:
        rows = []
        if self.history_path.exists():
            rows = [json.loads(line) for line in self.history_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        current = self.active()
        if len(rows) < 2 or current is None:
            return RollbackResult(False, str(current.get("fingerprint", "")) if current else "", "", dry_run, "rollback_target_missing")
        previous = rows[-2]
        result = RollbackResult(True, str(previous.get("fingerprint", "")), str(current.get("fingerprint", "")), dry_run, "rollback")
        if not dry_run:
            self.path.write_text(json.dumps(previous, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        return result


__all__ = ["ReleaseManifest", "HealthReport", "DeployPlan", "HealthGate", "RollbackManager", "RollbackResult", "stable_fingerprint"]
