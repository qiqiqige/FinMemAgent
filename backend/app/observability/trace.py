from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any, Iterator
from uuid import uuid4


@dataclass
class TraceEvent:
    trace_id: str
    thread_id: str
    stage: str
    detail: str = ""
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    latency_ms: float = 0.0
    token_used: int = 0
    attributes: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "thread_id": self.thread_id,
            "stage": self.stage,
            "detail": self.detail,
            "started_at": self.started_at,
            "latency_ms": self.latency_ms,
            "token_used": self.token_used,
            **self.attributes,
        }


class TraceStore:
    def __init__(self, path: str | Path | None = None, telemetry: Any | None = None) -> None:
        self.path = Path(path) if path else None
        self.telemetry = telemetry
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def append(self, thread_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            self._events.setdefault(thread_id, []).append(dict(event))
            if self.path:
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps({"thread_id": thread_id, **event}, ensure_ascii=False) + "\n")
            if self.telemetry is not None:
                self.telemetry.record_event({"thread_id": thread_id, **event})

    def get(self, thread_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._events.get(thread_id, []))

    def clear(self, thread_id: str) -> None:
        with self._lock:
            self._events.pop(thread_id, None)


@contextmanager
def trace_span(
    name: str,
    *,
    thread_id: str = "",
    trace_store: TraceStore | None = None,
    detail: str = "",
    **attributes: object,
) -> Iterator[dict[str, Any]]:
    started = perf_counter()
    event = TraceEvent(
        trace_id=str(uuid4()),
        thread_id=thread_id,
        stage=name,
        detail=detail,
        attributes=dict(attributes),
    )
    try:
        yield event.as_dict()
    except Exception as exc:
        event.attributes["error"] = type(exc).__name__
        raise
    finally:
        event.latency_ms = round((perf_counter() - started) * 1000, 2)
        if trace_store:
            trace_store.append(thread_id, event.as_dict())
