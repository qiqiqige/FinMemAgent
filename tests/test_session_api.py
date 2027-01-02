from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.main import _session_store, app


def test_chat_persists_session_and_supports_search_export():
    client = TestClient(app)
    thread_id = f"test-session-{uuid4().hex}"
    response = client.post(
        "/v1/chat",
        json={
            "thread_id": thread_id,
            "query": "exp022-search",
            "doc_ids": ["doc-session"],
            "token_budget": 400,
            "candidate_evidence": [
                {
                    "evidence_id": "ev-session",
                    "doc_id": "doc-session",
                    "page": 3,
                    "text": "营业收入为 120 亿元。",
                    "token_count": 8,
                    "fact_ids": ["revenue"],
                    "support_score": 0.95,
                }
            ],
        },
    )
    assert response.status_code == 200
    listed = client.get("/v1/sessions", params={"query": "exp022-search", "limit": 10})
    assert listed.status_code == 200
    assert any(item["thread_id"] == thread_id for item in listed.json()["sessions"])
    detail = client.get(f"/v1/sessions/{thread_id}")
    assert detail.status_code == 200
    assert detail.json()["last_response"]["thread_id"] == thread_id
    exported = client.get(f"/v1/sessions/{thread_id}/export", params={"format": "markdown"})
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/markdown")
    assert "exp022-search" in exported.text


def test_failed_session_replay_is_dry_run_and_redacts_secret():
    client = TestClient(app)
    thread_id = f"test-failed-session-{uuid4().hex}"
    _session_store.upsert(
        {
            "thread_id": thread_id,
            "title": "失败回放",
            "status": "failed",
            "last_query": "失败问题",
            "last_answer": "",
            "query_count": 1,
        },
        request_payload={
            "query": "失败问题",
            "token_budget": 300,
            "model_api_key": "sk-this-must-not-leak",
            "doc_ids": ["doc-failed"],
        },
    )
    replay = client.post(f"/v1/sessions/{thread_id}/replay", json={})
    assert replay.status_code == 200
    body = replay.json()
    assert body["dry_run"] is True
    assert body["payload"]["query"] == "失败问题"
    assert "model_api_key" not in body["payload"]


def test_completed_session_replay_is_rejected():
    client = TestClient(app)
    thread_id = f"test-completed-session-{uuid4().hex}"
    _session_store.upsert(
        {"thread_id": thread_id, "title": "已完成", "status": "completed", "last_query": "已完成问题"},
        request_payload={"query": "已完成问题", "token_budget": 300},
    )
    replay = client.post(f"/v1/sessions/{thread_id}/replay", json={})
    assert replay.status_code == 409
    assert replay.json()["detail"] == "session_not_replayable"
