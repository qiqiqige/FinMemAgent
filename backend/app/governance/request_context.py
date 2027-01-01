"""Request governance primitives for cancellation and deadlines."""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional


class GovernanceError(RuntimeError):
    """Stable error raised by request lifecycle governance."""

    def __init__(self, code: str, message: str = "", *, status_code: int = 500, retryable: bool = False, request_id: str = "") -> None:
        self.code = str(code or "governance_error")
        self.message = str(message or self.code)
        self.status_code = int(status_code)
        self.retryable = bool(retryable)
        self.request_id = str(request_id or "")
        super().__init__(self.message)

    def to_dict(self) -> dict[str, object]:
        return {"code": self.code, "message": self.message, "status_code": self.status_code, "retryable": self.retryable, "request_id": self.request_id}

    @classmethod
    def cancelled(cls, request_id: str = "", reason: str = "request_cancelled") -> "GovernanceError":
        return cls(reason or "request_cancelled", "request was cancelled", status_code=499, request_id=request_id)

    @classmethod
    def deadline(cls, request_id: str = "") -> "GovernanceError":
        return cls("deadline_exceeded", "request deadline exceeded", status_code=504, retryable=True, request_id=request_id)

    @classmethod
    def timeout(cls, request_id: str = "", operation: str = "operation") -> "GovernanceError":
        return cls("operation_timeout", f"{operation} timed out", status_code=504, retryable=True, request_id=request_id)


class CancellationToken:
    """Thread-safe cancellation signal shared by child request contexts."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._reason = "request_cancelled"

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str:
        return self._reason

    def cancel(self, reason: str = "request_cancelled") -> bool:
        if self._event.is_set():
            return False
        self._reason = str(reason or "request_cancelled")
        self._event.set()
        return True

    def check(self, request_id: str = "") -> None:
        if self.cancelled:
            raise GovernanceError.cancelled(request_id, self.reason)


@dataclass
class RequestContext:
    """Request-scoped state propagated through agents, tools and retrieval."""

    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    workspace_id: str = ""
    subject: str = ""
    route: str = ""
    deadline_at: Optional[float] = None
    cancellation: CancellationToken = field(default_factory=CancellationToken, repr=False)
    parent: Optional["RequestContext"] = field(default=None, repr=False, compare=False)

    @classmethod
    def from_timeout(cls, timeout_seconds: Optional[float], **kwargs: object) -> "RequestContext":
        deadline = None if timeout_seconds is None else time.monotonic() + max(0.0, float(timeout_seconds))
        return cls(deadline_at=deadline, **kwargs)

    @property
    def cancelled(self) -> bool:
        return self.cancellation.cancelled or bool(self.parent and self.parent.cancelled)

    @property
    def deadline_exceeded(self) -> bool:
        if self.parent and self.parent.deadline_exceeded:
            return True
        return self.deadline_at is not None and time.monotonic() >= self.deadline_at

    def cancel(self, reason: str = "request_cancelled") -> bool:
        return self.cancellation.cancel(reason)

    def remaining_seconds(self) -> Optional[float]:
        values = []
        if self.deadline_at is not None:
            values.append(max(0.0, self.deadline_at - time.monotonic()))
        if self.parent:
            parent_remaining = self.parent.remaining_seconds()
            if parent_remaining is not None:
                values.append(parent_remaining)
        return min(values) if values else None

    def check(self) -> None:
        if self.cancelled:
            if self.cancellation.cancelled:
                reason = self.cancellation.reason
            elif self.parent and self.parent.cancellation.cancelled:
                reason = self.parent.cancellation.reason
            else:
                reason = "parent_cancelled"
            raise GovernanceError.cancelled(self.request_id, reason)
        if self.deadline_exceeded:
            raise GovernanceError.deadline(self.request_id)

    def child(self, *, route: str = "", timeout_seconds: Optional[float] = None, request_id: str = "") -> "RequestContext":
        parent_remaining = self.remaining_seconds()
        timeout = timeout_seconds
        if parent_remaining is not None:
            timeout = parent_remaining if timeout is None else min(parent_remaining, max(0.0, float(timeout)))
        return RequestContext.from_timeout(
            timeout,
            request_id=request_id or uuid.uuid4().hex,
            workspace_id=self.workspace_id,
            subject=self.subject,
            route=route or self.route,
            parent=self,
        )


__all__ = ["CancellationToken", "GovernanceError", "RequestContext"]
