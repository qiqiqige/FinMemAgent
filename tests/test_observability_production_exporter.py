from backend.app.observability.production_exporter import ObservabilityConfig, ProductionExporter, SamplingPolicy, TraceEnvelope, redact_payload


def test_production_health_requires_endpoint_and_secret():
    config = ObservabilityConfig(provider="phoenix", endpoint="https://phoenix", auth_secret_ref="PHOENIX_KEY", environment="prod", enabled=True)
    assert ProductionExporter(config, secret_resolver=lambda ref: "secret" if ref == "PHOENIX_KEY" else "").health()["configured"] is True
    assert ProductionExporter(config, secret_resolver=lambda _: "").health()["degraded"] is True


def test_redaction_preserves_evidence_locator_and_removes_sensitive_values():
    payload = redact_payload({"workspace_id": "ws-1", "raw_prompt": "salary", "authorization": "Bearer x", "evidence_id": "doc:p1:e1", "nested": {"api_key": "secret"}})
    assert payload["workspace_id"] == "[redacted]" and payload["raw_prompt"] == "[redacted]" and payload["authorization"] == "[redacted]"
    assert payload["evidence_id"] == "doc:p1:e1" and payload["nested"]["api_key"] == "[redacted]"


def test_error_scope_and_latency_force_tail_sampling():
    policy = SamplingPolicy(ObservabilityConfig(sample_rate=0.0, latency_threshold_ms=100))
    assert policy.should_sample(TraceEnvelope("error", error_code="upstream_timeout"), random_value=0.99)
    assert policy.should_sample(TraceEnvelope("scope", evidence_quality={"scope_leak_rate": 1}), random_value=0.99)
    assert policy.should_sample(TraceEnvelope("slow", latency_ms=101), random_value=0.99)
    assert not policy.should_sample(TraceEnvelope("ok"), random_value=0.99)


def test_export_is_non_blocking_and_queue_flushes():
    exporter = ProductionExporter(ObservabilityConfig(sample_rate=1.0, queue_size=1, enabled=True))
    first = exporter.export(TraceEnvelope("one"))
    second = exporter.export(TraceEnvelope("two"))
    assert first.queued and second.queued is False
    received = []
    assert exporter.flush(received.append) == 1 and received[0]["trace_id"] == "one"


def test_forced_error_replaces_low_priority_when_queue_full():
    exporter = ProductionExporter(ObservabilityConfig(sample_rate=1.0, queue_size=1, enabled=True))
    exporter.export(TraceEnvelope("one"))
    result = exporter.export(TraceEnvelope("error", error_code="failed"))
    assert result.queued and exporter.pending_count == 1
    received = []
    exporter.flush(received.append)
    assert received[0]["trace_id"] == "error"
