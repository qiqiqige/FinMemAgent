"""Workspace-scoped tombstone and retention lifecycle for persisted resources.

The manager is an in-memory lifecycle adapter used by the smoke tests and can be
backed by PostgreSQL later. It keeps deletion intent auditable and never purges a
resource before the retention deadline or while a legal hold is active.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional


def _utc(value: Optional[datetime] = None) -> datetime:
    item = value or datetime.now(timezone.utc)
    if item.tzinfo is None:
        return item.replace(tzinfo=timezone.utc)
    return item.astimezone(timezone.utc)


@dataclass(frozen=True)
class DeletionRequest:
    workspace_id: str
    subject: str
    resource_ids: tuple[str, ...] = ()
    reason: str = ""
    requested_at: str = ""
    legal_hold: bool = False
    retention_days: int = 30

    def __post_init__(self) -> None:
        object.__setattr__(self, "workspace_id", str(self.workspace_id or "").strip())
        object.__setattr__(self, "subject", str(self.subject or "").strip())
        object.__setattr__(self, "resource_ids", tuple(dict.fromkeys(str(item).strip() for item in self.resource_ids if str(item).strip())))
        object.__setattr__(self, "reason", str(self.reason or "").strip())
        object.__setattr__(self, "retention_days", max(0, int(self.retention_days or 0)))
        if not self.requested_at:
            object.__setattr__(self, "requested_at", _utc().isoformat())


@dataclass
class ResourceLifecycle:
    resource_id: str
    workspace_id: str
    metadata: Dict[str, Any] = field(default_factory=dict)
    legal_hold: bool = False
    tombstoned_at: Optional[str] = None
    purge_after: Optional[str] = None
    purged_at: Optional[str] = None
    deletion_request_id: str = ""

    @property
    def tombstoned(self) -> bool:
        return bool(self.tombstoned_at) and not self.purged_at

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self) | {"tombstoned": self.tombstoned}


@dataclass
class DeletionResult:
    request_id: str
    allowed: bool
    tombstoned_resources: List[str] = field(default_factory=list)
    purged_resources: List[str] = field(default_factory=list)
    blocked_legal_hold: List[str] = field(default_factory=list)
    blocked_workspace: List[str] = field(default_factory=list)
    already_tombstoned: List[str] = field(default_factory=list)
    audit_event_ids: List[str] = field(default_factory=list)
    reason: str = ""

    @property
    def tombstone_count(self) -> int:
        return len(self.tombstoned_resources)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class DataRetentionManager:
    """Manage workspace-scoped lifecycle records with append-only audit events."""

    def __init__(self, *, default_retention_days: int = 30) -> None:
        self.default_retention_days = max(0, int(default_retention_days))
        self._resources: Dict[str, ResourceLifecycle] = {}
        self._audit: List[Dict[str, Any]] = []

    def register_resource(self, resource_id: str, workspace_id: str, *, metadata: Optional[Mapping[str, Any]] = None, legal_hold: bool = False) -> ResourceLifecycle:
        resource_id = str(resource_id or "").strip()
        workspace_id = str(workspace_id or "").strip()
        if not resource_id or not workspace_id:
            raise ValueError("resource_id and workspace_id are required")
        existing = self._resources.get(resource_id)
        if existing and existing.workspace_id != workspace_id:
            raise ValueError("resource already belongs to another workspace")
        if existing:
            existing.metadata.update(dict(metadata or {}))
            existing.legal_hold = bool(legal_hold or existing.legal_hold)
            return existing
        item = ResourceLifecycle(resource_id, workspace_id, dict(metadata or {}), bool(legal_hold))
        self._resources[resource_id] = item
        return item

    def set_legal_hold(self, resource_id: str, enabled: bool = True) -> ResourceLifecycle:
        item = self._resources.get(str(resource_id or "").strip())
        if item is None:
            raise KeyError(resource_id)
        item.legal_hold = bool(enabled)
        return item

    def _audit_event(self, *, request_id: str, workspace_id: str, subject: str, action: str, resource_id: str, decision: str, reason: str = "") -> str:
        event_id = uuid.uuid4().hex
        self._audit.append({
            "event_id": event_id,
            "timestamp": _utc().isoformat(),
            "request_id": request_id,
            "workspace_id": workspace_id,
            "subject": subject,
            "action": action,
            "resource_id": resource_id,
            "decision": decision,
            "reason": reason,
        })
        return event_id

    def request_delete(self, request: DeletionRequest, *, now: Optional[datetime] = None, purge: bool = False, confirm: bool = False) -> DeletionResult:
        request_id = uuid.uuid4().hex
        current = _utc(now)
        result = DeletionResult(request_id=request_id, allowed=True)
        if not request.workspace_id or not request.subject or not request.reason:
            result.allowed = False
            result.reason = "workspace_subject_reason_required"
            result.audit_event_ids.append(self._audit_event(request_id=request_id, workspace_id=request.workspace_id, subject=request.subject, action="delete", resource_id="", decision="deny", reason=result.reason))
            return result
        for resource_id in request.resource_ids:
            item = self._resources.get(resource_id)
            if item is None:
                result.blocked_workspace.append(resource_id)
                result.audit_event_ids.append(self._audit_event(request_id=request_id, workspace_id=request.workspace_id, subject=request.subject, action="delete", resource_id=resource_id, decision="deny", reason="resource_missing"))
                continue
            if item.workspace_id != request.workspace_id:
                result.blocked_workspace.append(resource_id)
                result.audit_event_ids.append(self._audit_event(request_id=request_id, workspace_id=request.workspace_id, subject=request.subject, action="delete", resource_id=resource_id, decision="deny", reason="workspace_mismatch"))
                continue
            if request.legal_hold or item.legal_hold:
                result.blocked_legal_hold.append(resource_id)
                result.audit_event_ids.append(self._audit_event(request_id=request_id, workspace_id=request.workspace_id, subject=request.subject, action="delete", resource_id=resource_id, decision="deny", reason="legal_hold"))
                continue
            if item.tombstoned:
                result.already_tombstoned.append(resource_id)
            else:
                item.tombstoned_at = current.isoformat()
                item.purge_after = (current + timedelta(days=request.retention_days or self.default_retention_days)).isoformat()
                item.deletion_request_id = request_id
                result.tombstoned_resources.append(resource_id)
            result.audit_event_ids.append(self._audit_event(request_id=request_id, workspace_id=request.workspace_id, subject=request.subject, action="tombstone", resource_id=resource_id, decision="allow", reason=request.reason))
        if result.blocked_legal_hold or result.blocked_workspace:
            result.allowed = False
        if purge and confirm:
            purged = self.purge_due(request.workspace_id, resource_ids=request.resource_ids, now=current, confirm=True, subject=request.subject, request_id=request_id)
            result.purged_resources.extend(purged)
        return result

    tombstone = request_delete

    def purge_due(self, workspace_id: str, *, resource_ids: Optional[Iterable[str]] = None, now: Optional[datetime] = None, confirm: bool = False, subject: str = "system", request_id: str = "") -> List[str]:
        if not confirm:
            return []
        current = _utc(now)
        selected = set(str(item).strip() for item in resource_ids) if resource_ids is not None else set(self._resources)
        purged: List[str] = []
        for resource_id in selected:
            item = self._resources.get(resource_id)
            if item is None or item.workspace_id != workspace_id or not item.tombstoned or item.legal_hold or not item.purge_after:
                continue
            if current < datetime.fromisoformat(item.purge_after):
                continue
            item.purged_at = current.isoformat()
            purged.append(resource_id)
            self._audit_event(request_id=request_id or uuid.uuid4().hex, workspace_id=workspace_id, subject=subject, action="purge", resource_id=resource_id, decision="allow", reason="retention_elapsed")
        return purged

    def resource(self, resource_id: str) -> Optional[ResourceLifecycle]:
        return self._resources.get(str(resource_id or "").strip())

    def audit_events(self, *, workspace_id: Optional[str] = None) -> List[Dict[str, Any]]:
        if workspace_id is None:
            return list(self._audit)
        return [item for item in self._audit if item["workspace_id"] == workspace_id]

    def resources(self, *, workspace_id: Optional[str] = None, include_purged: bool = False) -> List[ResourceLifecycle]:
        values = list(self._resources.values())
        if workspace_id is not None:
            values = [item for item in values if item.workspace_id == workspace_id]
        if not include_purged:
            values = [item for item in values if not item.purged_at]
        return values


__all__ = ["DataRetentionManager", "DeletionRequest", "DeletionResult", "ResourceLifecycle"]
