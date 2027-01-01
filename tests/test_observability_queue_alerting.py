from backend.app.observability.alerting import AlertManager, AlertRule
from backend.app.observability.export_queue import ExportQueue, ExportQueueConfig, ExportTransportError, QueueItem


def test_queue_drops_low_priority_and_buffers_error(tmp_path):
    queue = ExportQueue(ExportQueueConfig(max_size=1, durable_buffer_path=str(tmp_path / "errors.jsonl")))
    assert queue.enqueue(QueueItem({"span": 1}, priority="normal")).accepted
    assert queue.enqueue(QueueItem({"span": 2}, priority="low")).dropped
    result = queue.enqueue(QueueItem({"span": 3}, priority="error"))
    assert result.durable_buffered
    assert (tmp_path / "errors.jsonl").exists()


def test_queue_retries_then_sends():
    queue = ExportQueue(ExportQueueConfig(max_size=2, max_retries=2, backoff_seconds=0), sleeper=lambda _: None)
    queue.enqueue({"span": 1}, priority="normal")
    attempts = {"count": 0}
    def sender(payload):
        attempts["count"] += 1
        if attempts["count"] < 2:
            raise ExportTransportError("upstream_unavailable", retryable=True)
        return True
    report = queue.flush(sender)
    assert report["sent"] == 1 and report["retried"] == 1


def test_alerts_deduplicate_inside_cooldown():
    manager = AlertManager([AlertRule("latency", "p95_latency_ms", 500, cooldown_seconds=10)])
    assert len(manager.evaluate({"p95_latency_ms": 600}, now=100)) == 1
    assert len(manager.evaluate({"p95_latency_ms": 700}, now=105)) == 0
    assert len(manager.evaluate({"p95_latency_ms": 700}, now=111)) == 1
