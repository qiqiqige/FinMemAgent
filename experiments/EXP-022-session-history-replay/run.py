"""Offline acceptance smoke for session history, export, and replay."""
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
    from backend.app.sessions import SessionRecord, SessionReplayError, SessionStore

    with tempfile.TemporaryDirectory(prefix="exp022-sessions-") as directory:
        store = SessionStore(Path(directory) / "sessions.jsonl")
        completed = SessionRecord(
            thread_id="thread-completed-" + "a" * 40,
            title="年度利润比较",
            status="completed",
            query_count=1,
            workspace_id="ws-a",
            document_ids=["doc-a"],
            last_query="比较 2024 和 2025 年利润",
            last_answer="利润上升",
            evidence_ids=["ev-a"],
        )
        failed = SessionRecord(
            thread_id="thread-failed-" + "b" * 40,
            title="失败的表格核对",
            status="failed",
            query_count=1,
            workspace_id="ws-a",
            last_query="核对现金流单位",
            failure_code="timeout",
        )
        other = SessionRecord(
            thread_id="thread-other-" + "c" * 40,
            title="其他 workspace",
            status="completed",
            workspace_id="ws-b",
            last_query="利润问题",
        )
        store.upsert(completed, request_payload={"query": completed.last_query, "token_budget": 4000})
        store.upsert(
            failed,
            request_payload={
                "query": failed.last_query,
                "doc_ids": ["doc-a"],
                "token_budget": 1000,
                "api_key": "sk-exp022-secret",
            },
        )
        store.upsert(other)
        search = store.search("利润", workspace_id="ws-a")
        export_json = store.export(completed.thread_id, format="json")
        export_markdown = store.export(completed.thread_id, format="markdown")
        replay = store.replay_payload(failed.thread_id, workspace_id="ws-a")
        try:
            store.replay_payload(completed.thread_id, workspace_id="ws-a")
            completed_replay_blocked = False
        except SessionReplayError:
            completed_replay_blocked = True
        cross_workspace = store.search("利润", workspace_id="ws-b")

    html = (REPO_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    app = (REPO_ROOT / "frontend" / "app.js").read_text(encoding="utf-8")
    frontend_contract = all(
        marker in html or marker in app
        for marker in ("session-drawer", "session-search-input", "/v1/sessions", "准备回放", "导出")
    )
    replay_text = json.dumps(replay, ensure_ascii=False)
    report = {
        "session_persist_rate": 1.0 if len(search) == 1 and search[0].thread_id == completed.thread_id else 0.0,
        "history_search_hit_rate": 1.0 if len(search) == 1 else 0.0,
        "export_schema_valid_rate": 1.0 if export_json["schema_version"] == "1.0" and "年度利润比较" in export_markdown else 0.0,
        "failed_replay_dry_run_rate": 1.0 if replay["query"] == failed.last_query and replay["thread_id"] == failed.thread_id and completed_replay_blocked else 0.0,
        "secret_redaction_rate": 1.0 if "sk-exp022-secret" not in replay_text and replay["query"] == failed.last_query else 0.0,
        "cross_workspace_leak_rate": 0.0 if cross_workspace else 1.0,
        "frontend_history_contract_rate": 1.0 if frontend_contract else 0.0,
        "real_model_call": False,
        "real_remote_api": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic local session store smoke only",
            "No model, remote API, workspace identity provider, or browser automation was used",
            "Replay output is a dry-run payload and never executes chat",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
