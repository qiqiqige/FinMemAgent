import json

import pytest

from backend.app.sessions import SessionRecord, SessionReplayError, SessionStore


def _record(status="completed", workspace_id="ws-a"):
    return SessionRecord(
        thread_id="thread-1",
        title="年度利润比较",
        status=status,
        query_count=1,
        document_ids=["doc-a"],
        last_query="比较 2023 年利润",
        last_answer="利润上升",
        failure_code="timeout" if status == "failed" else "",
        trace_event_count=3,
        quality={"citation_support": 1.0},
        workspace_id=workspace_id,
        evidence_ids=["ev-1"],
    )


def test_session_store_round_trips_append_only_jsonl(tmp_path):
    path = tmp_path / "sessions.jsonl"
    store = SessionStore(path)
    store.upsert(_record(), request_payload={"query": "比较 2023 年利润", "token_budget": 4000, "candidate_evidence": [{"text": "private"}]})
    loaded = SessionStore(path).get("thread-1")
    assert loaded is not None
    assert loaded.title == "年度利润比较"
    assert loaded.replay_request["query"] == "比较 2023 年利润"
    assert "candidate_evidence" not in loaded.replay_request
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1


def test_search_and_workspace_isolation(tmp_path):
    store = SessionStore(tmp_path / "sessions.jsonl")
    store.upsert(_record(workspace_id="ws-a"))
    other = _record(workspace_id="ws-b")
    other.thread_id = "thread-2"
    other.title = "保险条款"
    other.last_query = "保险免责条款"
    other.last_answer = "合同条款"
    store.upsert(other)
    assert [item.thread_id for item in store.search("利润", workspace_id="ws-a")] == ["thread-1"]
    assert store.search("利润", workspace_id="ws-b") == []
    assert [item.thread_id for item in store.list(workspace_id="ws-b")] == ["thread-2"]


def test_export_json_and_markdown(tmp_path):
    store = SessionStore(tmp_path / "sessions.jsonl")
    store.upsert(_record())
    payload = store.export("thread-1", trace=[{"stage": "verifier", "api_key": "sk-secret"}])
    assert payload["schema_version"] == "1.0"
    assert "[redacted]" in json.dumps(payload, ensure_ascii=False)
    markdown = store.export("thread-1", format="markdown")
    assert "# 年度利润比较" in markdown
    with pytest.raises(ValueError, match="unsupported_export_format"):
        store.export("thread-1", format="csv")


def test_failed_replay_requires_failure_and_is_sanitized(tmp_path):
    store = SessionStore(tmp_path / "sessions.jsonl")
    store.upsert(_record(status="failed"), request_payload={"query": "失败问题", "api_key": "sk-super-secret", "top_k": 5})
    payload = store.replay_payload("thread-1")
    assert payload["query"] == "失败问题"
    completed = SessionRecord(thread_id="ok", status="completed", replay_request={"query": "done"})
    store.upsert(completed)
    with pytest.raises(SessionReplayError, match="session_not_replayable"):
        store.replay_payload("ok")


def test_record_from_chat_keeps_only_replay_whitelist():
    request = {"thread_id": "t", "query": "问题", "doc_ids": ["doc"], "candidate_evidence": [{"text": "large"}], "token_budget": 512}
    response = {"thread_id": "t", "status": "failed", "answer": "", "warnings": ["timeout"], "trace": [{"stage": "retrieval"}], "token_used": 10, "token_budget": 512}
    from backend.app.sessions import record_from_chat
    record = record_from_chat(request, response)
    assert record.replay_eligible
    assert record.replay_request["doc_ids"] == ["doc"]
    assert "candidate_evidence" not in record.replay_request


def test_long_audit_identifiers_are_not_redacted_as_credentials(tmp_path):
    thread_id = "thread-" + ("a" * 40)
    doc_id = "doc-" + ("b" * 40)
    store = SessionStore(tmp_path / "sessions.jsonl")
    store.upsert(SessionRecord(thread_id=thread_id, document_ids=[doc_id], last_query="问题"))
    record = store.get(thread_id)
    assert record is not None
    assert record.thread_id == thread_id
    assert record.document_ids == [doc_id]


