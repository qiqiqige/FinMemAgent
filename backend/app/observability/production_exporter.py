"""Production-safe trace export contracts for Phoenix and Langfuse."""
from __future__ import annotations

import hashlib
import os
import threading
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, Mapping, Optional

_SENSITIVE_PARTS = ("authorization", "api_key", "apikey", "secret", "password", "token", "raw_prompt", "prompt", "document_text", "connection_string")


def redact_payload(value: Any) -> Any:
    if isinstance(value, Mapping):
        result: Dict[str, Any] = {}
        for key, item in value.items():
            normalized = str(key).lower()
            if any(part in normalized for part in _SENSITIVE_PARTS) or normalized in {"workspace_id", "workspace", "document_id", "doc_id"}:
                result[str(key)] = "[redacted]"
            else:
                result[str(key)] = redact_payload(item)
        return result
    if isinstance(value, (list, tuple, set)):
        return [redact_payload(item) for item in value]
    return value


@dataclass(frozen=True)
class ObservabilityConfig:
    provider: str = "phoenix"
    endpoint: str = ""
    auth_secret_ref: str = ""
    sample_rate: float = 0.1
    error_tail_sample: bool = True
    latency_threshold_ms: float = 3000.0
    queue_size: int = 256
    max_retries: int = 2
    environment: str = "dev"
    tls_verify: bool = True
    enabled: bool = False

    def __post_init__(self) -> None:
        provider = str(self.provider or "phoenix").strip().lower()
        if provider not in {"phoenix", "langfuse", "none"}:
            raise ValueError("unsupported observability provider")
        object.__setattr__(self, "provider", provider)
        object.__setattr__(self, "sample_rate", min(1.0, max(0.0, float(self.sample_rate))))
        object.__setattr__(self, "latency_threshold_ms", max(0.0, float(self.latency_threshold_ms)))
        object.__setattr__(self, "queue_size", max(1, int(self.queue_size)))
        object.__setattr__(self, "max_retries", max(0, int(self.max_retries)))

    @classmethod
    def from_env(cls) -> "ObservabilityConfig":
        return cls(
            provider=os.getenv("OBSERVABILITY_PROVIDER", "phoenix"),
            endpoint=os.getenv("OBSERVABILITY_ENDPOINT", ""),
            auth_secret_ref=os.getenv("OBSERVABILITY_AUTH_SECRET_REF", ""),
            sample_rate=float(os.getenv("OBSERVABILITY_SAMPLE_RATE", "0.1")),
            error_tail_sample=os.getenv("OBSERVABILITY_ERROR_TAIL_SAMPLE", "1") != "0",
            latency_threshold_ms=float(os.getenv("OBSERVABILITY_LATENCY_THRESHOLD_MS", "3000")),
            queue_size=int(os.getenv("OBSERVABILITY_QUEUE_SIZE", "256")),
            max_retries=int(os.getenv("OBSERVABILITY_MAX_RETRIES", "2")),
            environment=os.getenv("APP_ENV", os.getenv("ENVIRONMENT", "dev")),
            tls_verify=os.getenv("OBSERVABILITY_TLS_VERIFY", "1") != "0",
            enabled=os.getenv("OBSERVABILITY_EXPORT_ENABLED", "0") == "1",
        )

    def to_dict(self, *, redact: bool = True) -> Dict[str, Any]:
        payload = asdict(self)
        if redact:
            payload["endpoint_configured"] = bool(payload.pop("endpoint"))
            payload["auth_secret_ref_configured"] = bool(payload.pop("auth_secret_ref"))
        return payload


@dataclass(frozen=True)
class TraceEnvelope:
    trace_id: str
    span_id: str = ""
    workspace_id: str = ""
    agent_role: str = ""
    latency_ms: float = 0.0
    token_usage: int = 0
    evidence_quality: Mapping[str, Any] = field(default_factory=dict)
    error_code: str = ""
    attributes: Mapping[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self, *, redact: bool = True) -> Dict[str, Any]:
        payload = asdict(self)
        return redact_payload(payload) if redact else payload


@dataclass(frozen=True)
class ExportResult:
    accepted: bool
    sampled: bool
    redacted: bool
    queued: bool
    retryable: bool = False
    reason: str = ""
    trace_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class SamplingPolicy:
    def __init__(self, config: ObservabilityConfig) -> None:
        self.config = config

    @staticmethod
    def _force_tail(envelope: TraceEnvelope, threshold: float) -> bool:
        quality = {str(key).lower(): value for key, value in envelope.evidence_quality.items()}
        attributes = {str(key).lower(): value for key, value in envelope.attributes.items()}
        if envelope.error_code:
            return True
        for key in ("unsupported_claim", "unsupported_claim_rate", "scope_leak", "scope_leak_rate"):
            value = quality.get(key, attributes.get(key, 0))
            try:
                if float(value or 0) > 0:
                    return True
            except (TypeError, ValueError):
                if value:
                    return True
        return float(envelope.latency_ms) >= threshold

    def should_sample(self, envelope: TraceEnvelope, *, random_value: Optional[float] = None) -> bool:
        if self.config.error_tail_sample and self._force_tail(envelope, self.config.latency_threshold_ms):
            return True
        if random_value is None:
            digest = hashlib.sha256(envelope.trace_id.encode("utf-8")).hexdigest()[:12]
            random_value = int(digest, 16) / float(16**12)
        return float(random_value) < self.config.sample_rate


class ProductionExporter:
    def __init__(self, config: Optional[ObservabilityConfig] = None, *, secret_resolver: Optional[Callable[[str], str]] = None) -> None:
        self.config = config or ObservabilityConfig.from_env()
        self._secret_resolver = secret_resolver
        self._queue: Deque[Dict[str, Any]] = deque(maxlen=self.config.queue_size)
        self._lock = threading.Lock()
        self._dropped_low_priority = 0
        self._last_error = ""

    def _auth_configured(self) -> bool:
        if not self.config.auth_secret_ref:
            return False
        if self._secret_resolver is None:
            return False
        try:
            return bool(self._secret_resolver(self.config.auth_secret_ref))
        except Exception:
            return False

    def health(self) -> Dict[str, Any]:
        production = self.config.environment.lower() in {"prod", "production", "staging"}
        endpoint_ok = bool(self.config.endpoint)
        auth_ok = self._auth_configured() if production else True
        degraded = bool(self.config.enabled and (not endpoint_ok or not auth_ok or not self.config.tls_verify))
        return {"provider": self.config.provider, "enabled": self.config.enabled, "configured": endpoint_ok and auth_ok, "auth_configured": auth_ok, "degraded": degraded, "queued": self.pending_count, "dropped_low_priority": self._dropped_low_priority, "last_error": self._last_error}

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._queue)

    @property
    def dropped_low_priority(self) -> int:
        return self._dropped_low_priority

    def export(self, envelope: TraceEnvelope, *, random_value: Optional[float] = None) -> ExportResult:
        sampled = SamplingPolicy(self.config).should_sample(envelope, random_value=random_value)
        if not sampled:
            self._dropped_low_priority += 1
            return ExportResult(False, False, True, False, reason="head_sampled_out", trace_id=envelope.trace_id)
        payload = envelope.to_dict(redact=True)
        forced = SamplingPolicy._force_tail(envelope, self.config.latency_threshold_ms)
        with self._lock:
            if len(self._queue) >= self.config.queue_size and not forced:
                self._dropped_low_priority += 1
                return ExportResult(False, True, True, False, reason="queue_full_low_priority", trace_id=envelope.trace_id)
            if len(self._queue) >= self.config.queue_size and forced:
                self._queue.popleft()
                self._last_error = "queue_full_error_replaced_low_priority"
            self._queue.append(payload)
        return ExportResult(True, True, True, True, trace_id=envelope.trace_id)

    def flush(self, sender: Callable[[Mapping[str, Any]], None], *, limit: Optional[int] = None) -> int:
        sent = 0
        for _ in range(max(0, int(limit if limit is not None else self.config.queue_size))):
            with self._lock:
                if not self._queue:
                    break
                payload = self._queue[0]
            try:
                sender(payload)
            except Exception as exc:
                self._last_error = type(exc).__name__
                break
            with self._lock:
                if self._queue and self._queue[0] == payload:
                    self._queue.popleft()
            sent += 1
        return sent


__all__ = ["ObservabilityConfig", "TraceEnvelope", "ExportResult", "SamplingPolicy", "ProductionExporter", "redact_payload"]
