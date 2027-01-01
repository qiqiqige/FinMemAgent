import json

from backend.app.observability.alerting import AlertManager, AlertRule
from backend.app.observability.export_queue import ExportQueue, ExportQueueConfig, QueueItem
from backend.app.observability.production_exporter import ObservabilityConfig, ProductionExporter, TraceEnvelope


def test_production_health_requires_endpoint_and_auth():
    good = ProductionExporter(
        ObservabilityConfig(provider="phoenix", endpoint="https://example", auth_secret_ref="KEY", environment="production", enabled=True),
        secret_resolver=lambda name: "value" if name == "KEY" else "",
    )
    bad = ProductionExporter(ObservabilityConfig(provider="phoenix", environment="production", enabled=True))
    assert good.health()["configured"] and not good.health()["degraded"]
    assert bad.health()["degraded"]


def test_tail_sampling_and_redaction_keep_evidence_locator():
    exporter = ProductionExporter(ObservabilityConfig(sample_rate=0.0, error_tail_sample=True, latency_threshold_ms=1000, queue_size=2))
    result = exporter.export(TraceEnvelope("trace-1", error_code="scope_leak", attributes={"raw_prompt": "secret", "evidence_id": "ev-1", "locator": "p:1"}), random_value=0.99)
    payload = exporter._queue[0]
    assert result.sampled and result.queued
    assert "secret" not in json.dumps(payload) and "ev-1" in json.dumps(payload)


def test_queue_drops_low_and_buffers_error(tmp_path):
    queue = ExportQueue(ExportQueueConfig(max_size=1, durable_buffer_path=str(tmp_path / "buffer.jsonl")), sleeper=lambda _: None)
    assert queue.enqueue(QueueItem({"id": "1"}, priority="low")).queued
    assert queue.enqueue(QueueItem({"id": "2"}, priority="low")).dropped
    assert queue.enqueue(QueueItem({"id": "3"}, priority="error")).durable_buffered
    assert (tmp_path / "buffer.jsonl").exists()


def test_alert_cooldown_deduplicates_events():
    manager = AlertManager([AlertRule("queue_degraded", "degraded", 1, cooldown_seconds=60)])
    assert len(manager.evaluate({"degraded": 1}, now=100)) == 1
    assert len(manager.evaluate({"degraded": 1}, now=101)) == 0
