import pytest
from fastapi.testclient import TestClient
from uuid import uuid4

from backend.app.document.progress import ProgressStore, ProgressTransitionError
from backend.app.model_health import explain_model_health


def test_progress_is_monotonic_and_retry_is_idempotent(tmp_path):
    store = ProgressStore(tmp_path / "progress.jsonl")
    store.start("doc-a", total_pages=4)
    store.update("doc-a", "parsing", progress=0.25, processed_pages=1)
    store.update("doc-a", "table_reconstruction", progress=0.5, processed_pages=3, table_count=2)
    with pytest.raises(ProgressTransitionError, match="progress_phase_regression"):
        store.update("doc-a", "parsing", progress=0.1)
    failed = store.fail("doc-a", "timeout", retryable=True)
    assert failed.status == "failed" and failed.retryable
    retried = store.retry("doc-a")
    assert retried.phase == "queued" and retried.progress == 0
    assert store.retry("doc-a").phase == "queued"


def test_progress_completed_cannot_regress(tmp_path):
    store = ProgressStore(tmp_path / "progress.jsonl")
    store.start("doc-b")
    store.update("doc-b", "completed", progress=1.0)
    assert store.update("doc-b", "parsing", progress=0.2).phase == "completed"


def test_model_health_explanation_is_safe_and_actionable():
    disabled = explain_model_health({"enabled": False, "status": "disabled", "model": "Qwen", "base_url": "http://localhost:8000/v1?token=secret"})
    assert disabled["state"] == "disabled"
    assert "secret" not in disabled["endpoint"]
    assert disabled["reason_code"] == "model_calls_disabled"
    ready = explain_model_health({"enabled": True, "ok": True, "status": 200, "model": "Qwen", "base_url": "http://localhost:8000/v1"})
    assert ready["state"] == "ready" and ready["available"]
    offline = explain_model_health({"enabled": True, "ok": False, "status": "unavailable", "error": "RuntimeError"})
    assert offline["retryable"] and offline["reason_code"] == "model_endpoint_unavailable"


def test_api_exposes_progress_and_health_explanation():
    from backend.app.main import _progress_store, app

    doc_id = "progress-api-" + uuid4().hex
    _progress_store.start(doc_id, total_pages=2)
    client = TestClient(app)
    progress = client.get(f"/v1/documents/{doc_id}/progress")
    assert progress.status_code == 200
    assert progress.json()["phase"] == "queued"
    health = client.get("/v1/model/health")
    assert health.status_code == 200
    assert "explanation" in health.json()
