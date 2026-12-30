from __future__ import annotations

"""Optional OTLP exporter for Phoenix and Langfuse."""

import base64
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator


@dataclass
class TelemetryManager:
    enabled: bool = False
    provider: Any | None = None
    tracer: Any | None = None
    backend: str = "disabled"
    endpoint: str = ""
    error: str | None = None

    @classmethod
    def from_settings(cls, settings: Any) -> "TelemetryManager":
        phoenix_endpoint = str(getattr(settings, "phoenix_collector_endpoint", "") or "")
        langfuse_base = str(getattr(settings, "langfuse_base_url", "") or "").rstrip("/")
        public_key = str(getattr(settings, "langfuse_public_key", "") or "")
        secret_key = str(getattr(settings, "langfuse_secret_key", "") or "")
        enabled = bool(getattr(settings, "enable_telemetry", False))
        if not enabled:
            return cls()
        try:
            from opentelemetry import trace
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            headers: dict[str, str] = {}
            if phoenix_endpoint:
                endpoint = phoenix_endpoint.rstrip("/")
                if not endpoint.endswith("/v1/traces"):
                    endpoint += "/v1/traces"
                backend = "phoenix"
                api_key = str(getattr(settings, "phoenix_api_key", "") or "")
                if api_key:
                    headers["api_key"] = api_key
            elif langfuse_base and public_key and secret_key:
                endpoint = langfuse_base + "/api/public/otel/v1/traces"
                backend = "langfuse"
                token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
                headers["Authorization"] = f"Basic {token}"
            else:
                return cls(enabled=True, backend="misconfigured", error="set Phoenix or Langfuse OTLP settings")
            provider = TracerProvider(resource=Resource.create({"service.name": "fingraph-insight"}))
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, headers=headers)))
            trace.set_tracer_provider(provider)
            return cls(enabled=True, provider=provider, tracer=provider.get_tracer("fingraph-insight"), backend=backend, endpoint=endpoint)
        except Exception as exc:
            return cls(enabled=True, backend="error", error=type(exc).__name__)

    @contextmanager
    def span(self, name: str, attributes: dict[str, Any] | None = None) -> Iterator[Any]:
        if not self.tracer:
            yield None
            return
        with self.tracer.start_as_current_span(name) as span:
            for key, value in (attributes or {}).items():
                if value is not None:
                    span.set_attribute(key, str(value))
            yield span

    def record_event(self, event: dict[str, Any]) -> None:
        with self.span(str(event.get("stage", "trace")), event):
            return

    def health(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "backend": self.backend,
            "endpoint_configured": bool(self.endpoint),
            "error": self.error,
        }
