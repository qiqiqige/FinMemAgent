"""Bounded, non-blocking export queue for Phoenix and Langfuse spans."""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Mapping, Optional


@dataclass(frozen=True)
class QueueItem:
    payload: Dict[str, Any]
    priority: str = "normal"
    trace_id: str = ""
    retryable: bool = True
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self) -> None:
        priority = str(self.priority or "normal").lower()
        if priority not in {"low", "normal", "error"}:
            raise ValueError("priority must be low, normal or error")
        object.__setattr__(self, "priority", priority)
        object.__setattr__(self, "payload", dict(self.payload or {}))

    def to_dict(self) -> Dict[str, Any]:
        return {"payload": dict(self.payload), "priority": self.priority, "trace_id": self.trace_id, "retryable": self.retryable, "created_at": self.created_at}


@dataclass(frozen=True)
class ExportQueueConfig:
    max_size: int = 100
    max_retries: int = 2
    backoff_seconds: float = 0.05
    durable_buffer_path: str = "runtime/observability-error-buffer.jsonl"
    drop_low_priority: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "max_size", max(1, int(self.max_size)))
        object.__setattr__(self, "max_retries", max(0, int(self.max_retries)))
        object.__setattr__(self, "backoff_seconds", max(0.0, float(self.backoff_seconds)))


@dataclass(frozen=True)
class ExportResult:
    accepted: bool
    queued: bool = False
    dropped: bool = False
    retried: int = 0
    durable_buffered: bool = False
    reason: str = ""


class ExportTransportError(RuntimeError):
    def __init__(self, code: str, message: str = "", *, retryable: bool = True) -> None:
        self.code = str(code or "export_failed")
        self.retryable = bool(retryable)
        super().__init__(message or self.code)


class ExportQueue:
    """Thread-safe bounded queue. Error spans use a local durable buffer."""

    def __init__(self, config: Optional[ExportQueueConfig] = None, *, sleeper: Callable[[float], None] = time.sleep) -> None:
        self.config = config or ExportQueueConfig()
        self._queue: Deque[QueueItem] = deque()
        self._lock = threading.Lock()
        self._sleeper = sleeper
        self.enqueued = 0
        self.dropped = 0
        self.durable_buffered = 0

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._queue)

    def enqueue(self, item: QueueItem | Mapping[str, Any], *, priority: str = "normal", trace_id: str = "", retryable: bool = True) -> ExportResult:
        if not isinstance(item, QueueItem):
            item = QueueItem(dict(item), priority=priority, trace_id=trace_id, retryable=retryable)
        with self._lock:
            if len(self._queue) >= self.config.max_size:
                if item.priority == "low" and self.config.drop_low_priority:
                    self.dropped += 1
                    return ExportResult(False, dropped=True, reason="queue_full_low_priority")
                if item.priority == "error":
                    self._write_durable(item)
                    self.durable_buffered += 1
                    return ExportResult(False, durable_buffered=True, reason="queue_full_error_buffered")
                self.dropped += 1
                return ExportResult(False, dropped=True, reason="queue_full")
            self._queue.append(item)
            self.enqueued += 1
            return ExportResult(True, queued=True)

    def _write_durable(self, item: QueueItem) -> None:
        path = Path(self.config.durable_buffer_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(item.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")

    def flush(self, sender: Callable[[Dict[str, Any]], Any]) -> Dict[str, int]:
        sent = failed = retried = 0
        while True:
            with self._lock:
                if not self._queue:
                    break
                item = self._queue.popleft()
            attempts = 0
            while True:
                try:
                    result = sender(dict(item.payload))
                    if result is False:
                        raise ExportTransportError("export_rejected", retryable=item.retryable)
                    sent += 1
                    break
                except ExportTransportError as exc:
                    if exc.retryable and item.retryable and attempts < self.config.max_retries:
                        attempts += 1
                        retried += 1
                        self._sleeper(self.config.backoff_seconds * attempts)
                        continue
                    failed += 1
                    if item.priority == "error":
                        with self._lock:
                            self._write_durable(item)
                            self.durable_buffered += 1
                    break
                except Exception:
                    failed += 1
                    if item.priority == "error":
                        with self._lock:
                            self._write_durable(item)
                            self.durable_buffered += 1
                    break
        return {"sent": sent, "failed": failed, "retried": retried, "remaining": self.size}

    def health(self) -> Dict[str, Any]:
        return {"configured": True, "queue_size": self.size, "max_size": self.config.max_size, "degraded": self.size >= self.config.max_size, "durable_buffered": self.durable_buffered}


__all__ = ["QueueItem", "ExportQueueConfig", "ExportResult", "ExportTransportError", "ExportQueue"]
