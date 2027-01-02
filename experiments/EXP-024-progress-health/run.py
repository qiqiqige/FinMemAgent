"""Offline acceptance smoke for progress state and model health explanations."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
RESULT = ROOT / "results" / "smoke-report.json"


def main() -> int:
    from backend.app.document.progress import ProgressStore, ProgressTransitionError
    from backend.app.model_health import explain_model_health

    with tempfile.TemporaryDirectory(prefix="exp024-progress-") as directory:
        store = ProgressStore(Path(directory) / "progress.jsonl")
        store.start("doc-progress", total_pages=5)
        snapshots = [store.get("doc-progress")]
        for phase, value in (("parsing", 0.2), ("table_reconstruction", 0.45), ("indexing_lexical", 0.7), ("indexing_vector", 0.9), ("completed", 1.0)):
            snapshots.append(store.update("doc-progress", phase, progress=value, processed_pages=5, chunk_count=10, table_count=2, index_count=10))
        monotonic = all(left.progress <= right.progress for left, right in zip(snapshots, snapshots[1:]))
        phase_valid = [item.phase for item in snapshots] == ["queued", "parsing", "table_reconstruction", "indexing_lexical", "indexing_vector", "completed"]
        store.start("doc-failed", total_pages=2)
        store.update("doc-failed", "parsing", progress=0.3)
        failed = store.fail("doc-failed", "timeout", retryable=True)
        retry = store.retry("doc-failed")
        retry_again = store.retry("doc-failed")
        try:
            regression_blocked = store.update("doc-progress", "parsing", progress=0.1).phase == "completed"
        except ProgressTransitionError:
            regression_blocked = True

    disabled = explain_model_health({"enabled": False, "status": "disabled", "model": "Qwen3-0.6B", "base_url": "http://localhost:8000/v1?token=secret"})
    offline = explain_model_health({"enabled": True, "ok": False, "status": "unavailable", "error": "RuntimeError"})
    frontend = (REPO_ROOT / "frontend" / "app.js").read_text(encoding="utf-8") + (REPO_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    report = {
        "progress_monotonic_rate": 1.0 if monotonic else 0.0,
        "phase_transition_valid_rate": 1.0 if phase_valid and regression_blocked else 0.0,
        "failed_state_explanation_rate": 1.0 if failed.status == "failed" and failed.user_message and failed.retryable else 0.0,
        "retry_idempotency_rate": 1.0 if retry.phase == "queued" and retry_again.phase == "queued" and retry.progress == 0 else 0.0,
        "model_health_reason_rate": 1.0 if disabled["reason_code"] == "model_calls_disabled" and offline["reason_code"] == "model_endpoint_unavailable" else 0.0,
        "secret_free_user_message_rate": 1.0 if "secret" not in disabled["endpoint"] and "secret" not in disabled["user_message"] else 0.0,
        "frontend_progress_contract_rate": 1.0 if all(marker in frontend for marker in ("progressLabel", "/progress", "model-health-explanation", "explanation.user_message")) else 0.0,
        "real_upload": False,
        "real_model_call": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic progress and health explanation smoke only",
            "No document bytes, remote model endpoint, browser, or GPU was used",
            "Model health endpoint remains compatible with its raw fields and adds a safe explanation object",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
