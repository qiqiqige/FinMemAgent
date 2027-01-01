"""Append-only audit event sink with workspace-aware queries."""
from __future__ import annotations

import json
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional


@dataclass(frozen=True)
class AuditEvent:
    event_id: str
    timestamp: str
    subject: str
    workspace_id: str
    action: str
    resource_type: str
    resource_id: str
    decision: str
    reason: str = ""
    request_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        *,
        subject: str,
        workspace_id: str,
        action: str,
        resource_type: str,
        resource_id: str,
        decision: str,
        reason: str = "",
        request_id: str = "",
        metadata: Optional[dict[str, Any]] = None,
    ) -> "AuditEvent":
        return cls(
            event_id=uuid.uuid4().hex,
            timestamp=datetime.now(timezone.utc).isoformat(),
            subject=str(subject or ""),
            workspace_id=str(workspace_id or ""),
            action=str(action or ""),
            resource_type=str(resource_type or ""),
            resource_id=str(resource_id or ""),
            decision=str(decision or "deny"),
            reason=str(reason or ""),
            request_id=str(request_id or ""),
            metadata=dict(metadata or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AuditLog:
    """JSONL append-only sink. Existing events are never rewritten."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def append(self, event: AuditEvent | dict[str, Any]) -> AuditEvent:
        item = event if isinstance(event, AuditEvent) else AuditEvent(**dict(event))
        payload = item.to_dict()
        with self._lock:
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
        return item

    def query(
        self,
        *,
        workspace_id: Optional[str] = None,
        subject: Optional[str] = None,
        request_id: Optional[str] = None,
        decision: Optional[str] = None,
        limit: int = 100,
    ) -> list[AuditEvent]:
        if not self.path.exists():
            return []
        rows: list[AuditEvent] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = AuditEvent(**json.loads(line))
            if workspace_id is not None and item.workspace_id != workspace_id:
                continue
            if subject is not None and item.subject != subject:
                continue
            if request_id is not None and item.request_id != request_id:
                continue
            if decision is not None and item.decision != decision:
                continue
            rows.append(item)
        return rows[-max(0, int(limit)) :] if limit else rows

    def count(self) -> int:
        return len(self.query(limit=0))


__all__ = ["AuditEvent", "AuditLog"]
