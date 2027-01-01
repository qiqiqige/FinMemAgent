"""Controlled infrastructure fault injection for deterministic smoke tests.

Fault injection stays disabled unless ``ENABLE_FAULT_INJECTION=1`` or a caller
passes ``enabled=True`` for an explicit fake backend test. The module exposes
failure classification separately so clients can choose fail-open or fail-closed
behavior without embedding backend names in business code.
"""
from __future__ import annotations

import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, Iterable, Mapping, Optional


_SECRET_KEYS = {"password", "secret", "token", "api_key", "authorization", "connection_string", "uri", "url"}


def redact_fault_metadata(value: Any) -> Any:
    """Recursively redact credentials and connection metadata."""

    if isinstance(value, Mapping):
        result: Dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key).lower()
            result[str(key)] = "[redacted]" if any(secret in key_text for secret in _SECRET_KEYS) else redact_fault_metadata(item)
        return result
    if isinstance(value, (list, tuple, set)):
        return [redact_fault_metadata(item) for item in value]
    return value


@dataclass(frozen=True)
class FailurePolicy:
    backend: str
    operation: str
    fail_mode: str
    retryable: bool
    code: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def classify_backend_failure(backend: str, operation: str, *, error_code: str = "upstream_unavailable") -> FailurePolicy:
    """Classify an infrastructure failure without exposing connection details."""

    normalized_backend = str(backend or "unknown").strip().lower()
    normalized_operation = str(operation or "operation").strip().lower()
    is_read = normalized_operation in {"get", "read", "search", "query", "ping", "health"}
    fail_mode = "fail_open" if normalized_backend == "redis" and is_read else "fail_closed"
    retryable = str(error_code or "").lower() in {
        "upstream_unavailable",
        "connection_reset",
        "timeout",
        "pool_exhausted",
        "rate_limited",
    }
    return FailurePolicy(normalized_backend, normalized_operation, fail_mode, retryable, str(error_code or "upstream_unavailable"))


class FaultInjectionError(RuntimeError):
    """Stable error raised when a configured fault is applied."""

    def __init__(self, result: "FaultResult") -> None:
        self.result = result
        super().__init__(result.error_code)


@dataclass
class FaultSpec:
    backend: str
    operation: str
    error_code: str = "upstream_unavailable"
    remaining_calls: int = 1
    latency_ms: float = 0.0
    scope: str = ""
    retryable: Optional[bool] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.backend = str(self.backend or "*").strip().lower()
        self.operation = str(self.operation or "*").strip().lower()
        self.error_code = str(self.error_code or "upstream_unavailable").strip().lower()
        self.remaining_calls = max(0, int(self.remaining_calls or 0))
        self.latency_ms = max(0.0, float(self.latency_ms or 0.0))
        self.scope = str(self.scope or "").strip()
        self.metadata = dict(redact_fault_metadata(self.metadata) or {})


@dataclass(frozen=True)
class FaultResult:
    injected: bool
    backend: str
    operation: str
    error_code: str = ""
    retryable: bool = False
    request_id: str = ""
    latency_ms: float = 0.0
    fail_mode: str = "fail_closed"
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["metadata"] = redact_fault_metadata(payload["metadata"])
        return payload


class FaultInjector:
    """Apply finite fault specifications to fake backend operations."""

    def __init__(self, *, enabled: Optional[bool] = None, sleeper: Callable[[float], None] = time.sleep) -> None:
        self.enabled = bool(enabled) if enabled is not None else os.getenv("ENABLE_FAULT_INJECTION", "0") == "1"
        self._sleeper = sleeper
        self._specs: list[FaultSpec] = []

    def add(self, spec: FaultSpec | Mapping[str, Any]) -> FaultSpec:
        item = spec if isinstance(spec, FaultSpec) else FaultSpec(**dict(spec))
        self._specs.append(item)
        return item

    register = add

    def clear(self) -> None:
        self._specs.clear()

    def _matches(self, spec: FaultSpec, backend: str, operation: str, scope: str) -> bool:
        return (
            spec.remaining_calls > 0
            and spec.backend in {"*", backend.lower()}
            and spec.operation in {"*", operation.lower()}
            and (not spec.scope or spec.scope == scope)
        )

    def apply(
        self,
        backend: str,
        operation: str,
        *,
        request_id: str = "",
        scope: str = "",
        metadata: Optional[Mapping[str, Any]] = None,
    ) -> FaultResult:
        normalized_backend = str(backend or "unknown").strip().lower()
        normalized_operation = str(operation or "operation").strip().lower()
        if not self.enabled:
            return FaultResult(False, normalized_backend, normalized_operation, request_id=request_id)
        for spec in self._specs:
            if not self._matches(spec, normalized_backend, normalized_operation, scope):
                continue
            spec.remaining_calls -= 1
            if spec.latency_ms:
                self._sleeper(spec.latency_ms / 1000.0)
            policy = classify_backend_failure(normalized_backend, normalized_operation, error_code=spec.error_code)
            retryable = policy.retryable if spec.retryable is None else bool(spec.retryable)
            merged = redact_fault_metadata({**spec.metadata, **dict(metadata or {})})
            return FaultResult(True, normalized_backend, normalized_operation, spec.error_code, retryable, request_id or uuid.uuid4().hex, spec.latency_ms, policy.fail_mode, merged)
        return FaultResult(False, normalized_backend, normalized_operation, request_id=request_id)

    def raise_if_injected(self, result: FaultResult) -> None:
        if result.injected:
            raise FaultInjectionError(result)

    def check(self, backend: str, operation: str, **kwargs: Any) -> FaultResult:
        result = self.apply(backend, operation, **kwargs)
        self.raise_if_injected(result)
        return result


__all__ = [
    "FailurePolicy",
    "FaultInjectionError",
    "FaultInjector",
    "FaultResult",
    "FaultSpec",
    "classify_backend_failure",
    "redact_fault_metadata",
]
