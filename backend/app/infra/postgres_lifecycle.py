"""Database lifecycle contracts for migrations, backups and deletion."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_time(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def stable_fingerprint(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class MigrationSpec:
    version: str
    up_sql: str
    down_sql: str = ""
    dependencies: Tuple[str, ...] = ()
    destructive: bool = False
    checksum: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "version", _text(self.version))
        object.__setattr__(self, "up_sql", str(self.up_sql or ""))
        object.__setattr__(self, "down_sql", str(self.down_sql or ""))
        object.__setattr__(self, "dependencies", tuple(dict.fromkeys(_text(item) for item in self.dependencies if _text(item))))
        if not self.version:
            raise ValueError("migration version is required")
        checksum = self.checksum or stable_fingerprint({"version": self.version, "up_sql": self.up_sql, "down_sql": self.down_sql})
        object.__setattr__(self, "checksum", checksum)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self) | {"dependencies": list(self.dependencies)}


@dataclass
class MigrationPlan:
    current_version: str
    target_version: str
    migrations: List[MigrationSpec] = field(default_factory=list)
    blocked_reasons: List[str] = field(default_factory=list)
    destructive_steps: List[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.blocked_reasons

    def to_dict(self) -> Dict[str, Any]:
        return {
            "current_version": self.current_version,
            "target_version": self.target_version,
            "migrations": [item.to_dict() for item in self.migrations],
            "blocked_reasons": list(self.blocked_reasons),
            "destructive_steps": list(self.destructive_steps),
            "valid": self.valid,
        }


def _version_key(version: str) -> Tuple[Any, ...]:
    pieces: List[Any] = []
    for part in _text(version).replace("-", ".").split("."):
        try:
            pieces.append(int(part))
        except ValueError:
            pieces.append(part)
    return tuple(pieces)


class MigrationPlanner:
    def __init__(self, migrations: Iterable[MigrationSpec] = ()) -> None:
        self._migrations: Dict[str, MigrationSpec] = {}
        self._duplicate_drift: List[str] = []
        for migration in migrations:
            previous = self._migrations.get(migration.version)
            if previous and previous.checksum != migration.checksum:
                self._duplicate_drift.append(f"checksum_drift:{migration.version}")
            self._migrations[migration.version] = migration

    def plan(self, current_version: str, target_version: Optional[str] = None, *, applied_checksums: Optional[Mapping[str, str]] = None, allow_destructive: bool = False) -> MigrationPlan:
        current = _text(current_version)
        target = _text(target_version) if target_version else (max(self._migrations, key=_version_key) if self._migrations else current)
        blocked = list(self._duplicate_drift)
        destructive: List[str] = []
        if _version_key(target) < _version_key(current):
            blocked.append("downgrade_not_supported")
        for version, checksum in (applied_checksums or {}).items():
            spec = self._migrations.get(version)
            if spec and spec.checksum != checksum:
                blocked.append(f"checksum_drift:{version}")
        selected = [spec for version, spec in self._migrations.items() if _version_key(version) > _version_key(current) and _version_key(version) <= _version_key(target)]
        selected.sort(key=lambda item: _version_key(item.version))
        ordered: List[MigrationSpec] = []
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(spec: MigrationSpec) -> None:
            if spec.version in visited:
                return
            if spec.version in visiting:
                blocked.append(f"dependency_cycle:{spec.version}")
                return
            visiting.add(spec.version)
            for dependency in spec.dependencies:
                dependency_spec = self._migrations.get(dependency)
                if dependency_spec is None and _version_key(dependency) > _version_key(current):
                    blocked.append(f"missing_dependency:{spec.version}:{dependency}")
                elif dependency_spec is not None and _version_key(dependency) <= _version_key(target):
                    visit(dependency_spec)
            visiting.remove(spec.version)
            visited.add(spec.version)
            if spec not in ordered:
                ordered.append(spec)

        for spec in selected:
            visit(spec)
            if spec.destructive:
                destructive.append(spec.version)
                if not allow_destructive:
                    blocked.append(f"destructive_migration:{spec.version}")
        return MigrationPlan(current, target, ordered, list(dict.fromkeys(blocked)), destructive)


@dataclass(frozen=True)
class BackupManifest:
    backup_id: str
    source_db: str
    schema_version: str
    created_at: str
    object_uri: str
    sha256: str = ""
    size_bytes: int = 0
    retention_until: str = ""
    encryption_ref: str = ""

    def to_dict(self, *, redact: bool = True) -> Dict[str, Any]:
        payload = asdict(self)
        if redact:
            payload["source_db"] = "[redacted]"
            payload["encryption_ref"] = "[set]" if self.encryption_ref else ""
        return payload


@dataclass
class BackupResult:
    manifest: BackupManifest
    verified: bool
    reasons: List[str] = field(default_factory=list)
    retention_status: str = "missing"

    def to_dict(self) -> Dict[str, Any]:
        return {"manifest": self.manifest.to_dict(), "verified": self.verified, "reasons": list(self.reasons), "retention_status": self.retention_status}


def verify_backup(manifest: BackupManifest, *, now: Optional[datetime] = None) -> BackupResult:
    current = now or _now()
    reasons: List[str] = []
    if not manifest.backup_id or not manifest.source_db or not manifest.schema_version or not manifest.object_uri:
        reasons.append("required_metadata_missing")
    if not manifest.sha256 or len(manifest.sha256) < 16:
        reasons.append("checksum_missing")
    if not manifest.encryption_ref:
        reasons.append("encryption_ref_missing")
    retention = _parse_time(manifest.retention_until)
    if retention is None:
        reasons.append("retention_until_missing")
        retention_status = "missing"
    elif current >= retention:
        reasons.append("retention_expired")
        retention_status = "expired"
    else:
        retention_status = "active"
    return BackupResult(manifest, not reasons, list(dict.fromkeys(reasons)), retention_status)


@dataclass(frozen=True)
class RestoreRequest:
    backup_id: str
    target_db: str
    expected_schema: str
    dry_run: bool = True
    allow_destructive: bool = False


@dataclass
class RestoreResult:
    preflight_pass: bool
    dry_run: bool
    executed: bool
    rollback_point: str = ""
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def restore_backup(manifest: BackupManifest, request: RestoreRequest, *, current_schema: str = "", now: Optional[datetime] = None) -> RestoreResult:
    reasons = list(verify_backup(manifest, now=now).reasons)
    if not request.target_db:
        reasons.append("target_db_missing")
    if request.backup_id != manifest.backup_id:
        reasons.append("backup_id_mismatch")
    if request.expected_schema and request.expected_schema != manifest.schema_version:
        reasons.append("schema_mismatch")
    if current_schema and current_schema != request.expected_schema:
        reasons.append("target_schema_mismatch")
    reasons = list(dict.fromkeys(reasons))
    passed = not reasons
    return RestoreResult(passed, request.dry_run, bool(passed and not request.dry_run), f"restore:{manifest.backup_id}" if passed else "", reasons)
