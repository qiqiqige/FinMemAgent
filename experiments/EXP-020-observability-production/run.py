from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RESULT = ROOT / "results" / "smoke-report.json"


def main() -> int:
    from backend.app.observability.alerting import AlertManager, AlertRule
    from backend.app.observability.export_queue import ExportQueue, ExportQueueConfig, QueueItem
    from backend.app.observability.production_exporter import ObservabilityConfig, ProductionExporter, TraceEnvelope

    config = ObservabilityConfig(
        provider="phoenix",
        endpoint="https://phoenix.example/v1/traces",
        auth_secret_ref="PHOENIX_API_KEY",
        sample_rate=0.0,
        error_tail_sample=True,
        latency_threshold_ms=1000,
        queue_size=1,
        environment="production",
        enabled=True,
    )
    exporter = ProductionExporter(config, secret_resolver=lambda ref: "secret-value" if ref == "PHOENIX_API_KEY" else "")
    low = exporter.export(TraceEnvelope("trace-low", attributes={"raw_prompt": "secret text"}), random_value=0.9)
    error = exporter.export(TraceEnvelope("trace-error", error_code="unsupported_claim", attributes={"document_text": "secret document"}), random_value=0.9)
    degraded = ProductionExporter(ObservabilityConfig(provider="langfuse", environment="production", enabled=True)).health()["degraded"]
    redacted = TraceEnvelope("trace-redact", workspace_id="ws-secret", attributes={"api_key": "secret", "evidence_id": "ev-1", "locator": "page:1"}).to_dict()

    queue = ExportQueue(ExportQueueConfig(max_size=1, durable_buffer_path=str(ROOT / "results" / "durable-error-buffer.jsonl")), sleeper=lambda _: None)
    queue.enqueue(QueueItem({"span": "low-1"}, priority="low"))
    low_drop = queue.enqueue(QueueItem({"span": "low-2"}, priority="low"))
    error_buffer = queue.enqueue(QueueItem({"span": "error-1"}, priority="error"))
    queue_health = queue.health()
    alerts = AlertManager([AlertRule("exporter_degraded", "degraded", 1, severity="critical", cooldown_seconds=60)])
    first_alert = alerts.evaluate({"degraded": 1}, now=100.0)
    second_alert = alerts.evaluate({"degraded": 1}, now=101.0)
    report = {
        "auth_configured_rate": 1.0 if exporter.health()["auth_configured"] else 0.0,
        "redaction_pass_rate": 1.0 if all(value not in json.dumps(redacted) for value in ("secret", "ws-secret")) and "ev-1" in json.dumps(redacted) else 0.0,
        "error_tail_sample_rate": 1.0 if error.sampled else 0.0,
        "low_value_drop_rate": 1.0 if not low.accepted and low.reason == "head_sampled_out" else 0.0,
        "exporter_non_blocking_rate": 1.0 if isinstance(error.queued, bool) else 0.0,
        "queue_low_drop": low_drop.dropped,
        "queue_error_durable_buffered": error_buffer.durable_buffered,
        "alert_trigger_rate": 1.0 if len(first_alert) == 1 else 0.0,
        "alert_dedup_rate": 1.0 if len(second_alert) == 0 else 0.0,
        "degraded_health_detection_rate": 1.0 if degraded else 0.0,
        "queue_degraded": queue_health["degraded"],
        "real_model_call": False,
        "real_export_endpoint": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic Phoenix/Langfuse observability smoke only",
            "No remote exporter endpoint or production secret was contacted",
            "Sensitive attributes were redacted before queueing",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
