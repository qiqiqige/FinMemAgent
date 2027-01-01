"""Small, testable connection-pool contracts for Redis, Qdrant and PostgreSQL.

The manager keeps backend lifecycle policy separate from individual clients. A
real connector can be supplied by production wiring, while tests use the
deterministic in-process connection ids created here.
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional


class PoolGovernanceError(RuntimeError):
    """Stable error raised by pool lifecycle governance."""

    def __init__(self, code: str, message: str = "", *, retryable: bool = True) -> None:
        self.code = str(code or "pool_error")
        self.retryable = bool(retryable)
        super().__init__(message or self.code)


class PoolExhaustedError(PoolGovernanceError):
    def __init__(self, backend: str) -> None:
        super().__init__("pool_exhausted", f"{backend} pool exhausted", retryable=True)


class PoolUnavailableError(PoolGovernanceError):
    def __init__(self, backend: str) -> None:
        super().__init__("backend_unavailable", f"{backend} backend unavailable", retryable=True)


@dataclass(frozen=True)
class PoolConfig:
    backend: str
    min_size: int = 0
    max_size: int = 8
    acquire_timeout_seconds: float = 1.0
    idle_timeout_seconds: float = 60.0
    health_interval_seconds: float = 10.0
    fail_mode: str = "fail_closed"
    endpoint: str = ""

    def __post_init__(self) -> None:
        backend = str(self.backend or "").strip().lower()
        if not backend:
            raise ValueError("backend is required")
        min_size = max(0, int(self.min_size))
        max_size = max(1, int(self.max_size))
        if min_size > max_size:
            raise ValueError("min_size cannot exceed max_size")
        mode = str(self.fail_mode or "fail_closed").strip().lower()
        if mode in {"open", "fail-open"}:
            mode = "fail_open"
        if mode in {"closed", "fail-closed"}:
            mode = "fail_closed"
        if mode not in {"fail_open", "fail_closed"}:
            raise ValueError("fail_mode must be fail_open or fail_closed")
        object.__setattr__(self, "backend", backend)
        object.__setattr__(self, "min_size", min_size)
        object.__setattr__(self, "max_size", max_size)
        object.__setattr__(self, "acquire_timeout_seconds", max(0.0, float(self.acquire_timeout_seconds)))
        object.__setattr__(self, "idle_timeout_seconds", max(0.0, float(self.idle_timeout_seconds)))
        object.__setattr__(self, "health_interval_seconds", max(0.0, float(self.health_interval_seconds)))
        object.__setattr__(self, "fail_mode", mode)

    def to_dict(self, *, redact: bool = True) -> dict[str, Any]:
        payload = asdict(self)
        if redact:
            payload["endpoint_configured"] = bool(payload.pop("endpoint"))
        return payload


@dataclass
class HealthReport:
    backend: str
    configured: bool
    reachable: bool
    pool_size: int
    in_use: int
    available: int
    fail_mode: str
    degraded: bool = False
    last_error: str = ""
    checked_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ConnectionLease:
    """A connection lease whose release operation is safe to call repeatedly."""

    def __init__(
        self,
        *,
        backend: str,
        connection_id: str,
        request_id: str,
        acquired_at: float,
        release_callback: Callable[["ConnectionLease"], bool],
        degraded: bool = False,
        fallback: bool = False,
    ) -> None:
        self.backend = backend
        self.connection_id = connection_id
        self.request_id = request_id
        self.acquired_at = acquired_at
        self.degraded = degraded
        self.fallback = fallback
        self._release_callback = release_callback
        self._released = False
        self._lock = threading.Lock()

    @property
    def released(self) -> bool:
        with self._lock:
            return self._released

    def release(self) -> bool:
        with self._lock:
            if self._released:
                return False
            self._released = True
        return self._release_callback(self)

    def __enter__(self) -> "ConnectionLease":
        return self

    def __exit__(self, *_: Any) -> None:
        self.release()

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "connection_id": self.connection_id,
            "request_id": self.request_id,
            "acquired_at": self.acquired_at,
            "released": self.released,
            "degraded": self.degraded,
            "fallback": self.fallback,
        }


class PoolManager:
    """Bounded pool with explicit backend health and fail-open support."""

    def __init__(
        self,
        config: PoolConfig,
        *,
        connector: Optional[Callable[[], Any]] = None,
        health_checker: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.config = config
        self._connector = connector
        self._health_checker = health_checker
        self._available: list[Any] = []
        self._in_use: dict[str, Any] = {}
        self._lock = threading.RLock()
        self._reachable = True
        self._last_error = ""
        self._created = 0
        for _ in range(config.min_size):
            self._available.append(self._create_connection())

    def _create_connection(self) -> Any:
        self._created += 1
        if self._connector is not None:
            return self._connector()
        return f"{self.config.backend}-conn-{self._created}"

    def set_reachable(self, reachable: bool, *, error: str = "") -> None:
        with self._lock:
            self._reachable = bool(reachable)
            self._last_error = str(error or ("backend_unavailable" if not reachable else ""))

    def _check_reachable(self) -> bool:
        if self._health_checker is None:
            return self._reachable
        try:
            self._reachable = bool(self._health_checker())
            if self._reachable:
                self._last_error = ""
        except Exception as exc:
            self._reachable = False
            self._last_error = type(exc).__name__
        return self._reachable

    def acquire(self, *, request_id: str = "", timeout_seconds: Optional[float] = None) -> ConnectionLease:
        timeout = self.config.acquire_timeout_seconds if timeout_seconds is None else max(0.0, float(timeout_seconds))
        deadline = time.monotonic() + timeout
        request_id = request_id or uuid.uuid4().hex
        while True:
            with self._lock:
                reachable = self._check_reachable()
                if not reachable:
                    if self.config.fail_mode == "fail_open":
                        return ConnectionLease(
                            backend=self.config.backend,
                            connection_id=f"fallback-{uuid.uuid4().hex}",
                            request_id=request_id,
                            acquired_at=time.monotonic(),
                            release_callback=lambda _: True,
                            degraded=True,
                            fallback=True,
                        )
                    raise PoolUnavailableError(self.config.backend)
                if self._available:
                    connection = self._available.pop()
                elif len(self._in_use) + len(self._available) < self.config.max_size:
                    connection = self._create_connection()
                else:
                    connection = None
                if connection is not None:
                    connection_id = str(connection)
                    self._in_use[connection_id] = connection
                    return ConnectionLease(
                        backend=self.config.backend,
                        connection_id=connection_id,
                        request_id=request_id,
                        acquired_at=time.monotonic(),
                        release_callback=self._release,
                    )
            if time.monotonic() >= deadline:
                raise PoolExhaustedError(self.config.backend)
            time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))

    def _release(self, lease: ConnectionLease) -> bool:
        with self._lock:
            connection = self._in_use.pop(lease.connection_id, None)
            if connection is None:
                return False
            self._available.append(connection)
            return True

    def release(self, lease: ConnectionLease) -> bool:
        return lease.release()

    def health(self) -> HealthReport:
        with self._lock:
            reachable = self._check_reachable()
            return HealthReport(
                backend=self.config.backend,
                configured=bool(self.config.endpoint) or self._connector is not None or True,
                reachable=reachable,
                pool_size=len(self._available) + len(self._in_use),
                in_use=len(self._in_use),
                available=len(self._available),
                fail_mode=self.config.fail_mode,
                degraded=not reachable,
                last_error=self._last_error,
                checked_at=datetime.now(timezone.utc).isoformat(),
            )

    status = health

    def close(self) -> None:
        with self._lock:
            self._available.clear()
            self._in_use.clear()


__all__ = [
    "ConnectionLease",
    "HealthReport",
    "PoolConfig",
    "PoolExhaustedError",
    "PoolGovernanceError",
    "PoolManager",
    "PoolUnavailableError",
]
