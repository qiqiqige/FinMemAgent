"""Durable session history with safe export and explicit replay gates.

The local JSONL implementation is append-only. The API persists a small
session summary and a whitelisted chat request payload.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional


class SessionReplayError(RuntimeError):
    """Raised when a session is not eligible for explicit replay."""


_SECRET_PATTERN = re.compile(
    r"(?:sk-[A-Za-z0-9_-]+|Bearer\s+[A-Za-z0-9._-]+|[A-Za-z0-9+/]{32,}={0,2})"
)
_IDENTIFIER_KEYS = {
    "thread_id", "trace_id", "doc_id", "document_id", "evidence_id", "parent_id",
    "table_id", "workspace_id", "user_id", "release_id", "git_sha", "content_hash",
}
_REPLAY_KEYS = {
    "query", "doc_ids", "domain", "answer_format", "options", "token_budget",
    "top_k", "use_retrieval", "stream",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _redact(value: Any, *, key: str = "") -> Any:
    key_text = str(key).lower()
    if key_text in _IDENTIFIER_KEYS:
        return value
    sensitive_key = (
        key_text in {"token", "access_token", "refresh_token", "authorization"}
        or "api_key" in key_text
        or "secret" in key_text
        or "password" in key_text
    )
    if sensitive_key:
        return "[redacted]"
    if isinstance(value, Mapping):
        return {str(item_key): _redact(item, key=str(item_key)) for item_key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, tuple):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        return _SECRET_PATTERN.sub("[redacted]", value)
    return value


def _safe_request_payload(payload: Mapping[str, Any] | None, *, thread_id: str) -> dict[str, Any]:
    source = dict(payload or {})
    selected = {key: source[key] for key in _REPLAY_KEYS if key in source}
    selected["thread_id"] = thread_id
    return _redact(selected)


@dataclass
class SessionRecord:
    thread_id: str
    title: str = ""
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    status: str = "completed"
    query_count: int = 0
    document_ids: list[str] = field(default_factory=list)
    last_query: str = ""
    last_answer: str = ""
    last_response: dict[str, Any] = field(default_factory=dict, repr=False)
    failure_code: str = ""
    trace_event_count: int = 0
    quality: dict[str, float] = field(default_factory=dict)
    workspace_id: str = ""
    user_id: str = ""
    route_action: str = ""
    token_used: int = 0
    token_budget: int = 0
    evidence_ids: list[str] = field(default_factory=list)
    replay_request: dict[str, Any] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self.thread_id = str(self.thread_id or "").strip()
        if not self.thread_id:
            raise ValueError("thread_id_required")
        self.title = str(self.title or "").strip() or self.last_query[:80]
        self.document_ids = list(dict.fromkeys(str(item) for item in self.document_ids if str(item)))
        self.evidence_ids = list(dict.fromkeys(str(item) for item in self.evidence_ids if str(item)))
        self.quality = {str(key): float(value) for key, value in dict(self.quality or {}).items()}
        self.last_response = _redact(dict(self.last_response or {}))
        self.replay_request = _safe_request_payload(self.replay_request, thread_id=self.thread_id)

    @property
    def replay_eligible(self) -> bool:
        return self.status.lower() in {"failed", "degraded"}

    def to_dict(self, *, include_replay: bool = True) -> dict[str, Any]:
        payload = asdict(self)
        payload["document_ids"] = list(self.document_ids)
        payload["evidence_ids"] = list(self.evidence_ids)
        payload["quality"] = dict(self.quality)
        if not include_replay:
            payload.pop("replay_request", None)
        return _redact(payload)

    @classmethod
    def from_mapping(cls, payload: Mapping[str, Any]) -> "SessionRecord":
        fields = {name: payload[name] for name in cls.__dataclass_fields__ if name in payload}
        return cls(**fields)


def record_from_chat(request: Any, response: Any, trace: list[Mapping[str, Any]] | None = None) -> SessionRecord:
    """Build a redacted session summary from ChatRequest and ChatResponse-like objects."""
    request_payload = request.model_dump(mode="json") if hasattr(request, "model_dump") else dict(request or {})
    response_payload = response.model_dump(mode="json") if hasattr(response, "model_dump") else dict(response or {})
    query = str(request_payload.get("query", ""))
    evidence = response_payload.get("evidence", []) or []
    citations = response_payload.get("citations", []) or []
    return SessionRecord(
        thread_id=str(response_payload.get("thread_id") or request_payload.get("thread_id") or ""),
        title=query[:80],
        status=str(response_payload.get("status", "failed")),
        query_count=1,
        document_ids=request_payload.get("doc_ids", []),
        last_query=query,
        last_answer=str(response_payload.get("answer", "")),
        failure_code=(str(response_payload.get("warnings", [""])[0]) if response_payload.get("status") == "failed" and response_payload.get("warnings") else ""),
        trace_event_count=len(trace or response_payload.get("trace", []) or []),
        quality=response_payload.get("quality", {}) or {},
        last_response=response_payload,
        route_action=str(response_payload.get("route_action", "")),
        token_used=int(response_payload.get("token_used", 0) or 0),
        token_budget=int(response_payload.get("token_budget", request_payload.get("token_budget", 0)) or 0),
        evidence_ids=[str(item.get("evidence_id", "")) for item in [*evidence, *citations] if isinstance(item, Mapping) and item.get("evidence_id")],
        replay_request=_safe_request_payload(request_payload, thread_id=str(response_payload.get("thread_id") or request_payload.get("thread_id") or "")),
    )


class SessionStore:
    """Append-only local session index with deterministic search and export."""

    def __init__(self, path: str | Path | None = None, *, workspace_id: str = "") -> None:
        self.path = Path(path) if path else Path("runtime/sessions.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.workspace_id = str(workspace_id or "")
        self._records: dict[str, SessionRecord] = {}
        self._lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                if event.get("event", "upsert") != "upsert":
                    continue
                parsed = SessionRecord.from_mapping(event.get("record", event))
                self._records[parsed.thread_id] = parsed
            except (TypeError, ValueError, json.JSONDecodeError):
                continue

    def _visible(self, record: SessionRecord, workspace_id: str | None) -> bool:
        scope = self.workspace_id if workspace_id is None else str(workspace_id or "")
        return not scope or record.workspace_id == scope

    def upsert(self, record: SessionRecord | Mapping[str, Any], *, request_payload: Mapping[str, Any] | None = None) -> SessionRecord:
        parsed = record if isinstance(record, SessionRecord) else SessionRecord.from_mapping(record)
        with self._lock:
            previous = self._records.get(parsed.thread_id)
            if previous is not None:
                if not parsed.created_at:
                    parsed.created_at = previous.created_at
                if not parsed.query_count:
                    parsed.query_count = previous.query_count
                if not parsed.workspace_id:
                    parsed.workspace_id = previous.workspace_id
            if request_payload is not None:
                parsed.replay_request = _safe_request_payload(request_payload, thread_id=parsed.thread_id)
            parsed.updated_at = parsed.updated_at or _now()
            self._records[parsed.thread_id] = parsed
            event = {"event": "upsert", "record": parsed.to_dict(), "written_at": _now()}
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
            return parsed

    def get(self, thread_id: str, *, workspace_id: str | None = None) -> Optional[SessionRecord]:
        with self._lock:
            record = self._records.get(str(thread_id))
            return record if record is not None and self._visible(record, workspace_id) else None

    def list(self, *, limit: int = 50, offset: int = 0, status: str | None = None, workspace_id: str | None = None) -> list[SessionRecord]:
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        with self._lock:
            records = [item for item in self._records.values() if self._visible(item, workspace_id)]
            if status:
                records = [item for item in records if item.status.lower() == str(status).lower()]
            records.sort(key=lambda item: item.updated_at, reverse=True)
            return records[offset : offset + limit]

    def search(self, query: str, *, limit: int = 50, status: str | None = None, workspace_id: str | None = None) -> list[SessionRecord]:
        needle = str(query or "").strip().lower()
        if not needle:
            return self.list(limit=limit, status=status, workspace_id=workspace_id)
        records = self.list(limit=200, status=status, workspace_id=workspace_id)
        matches = []
        for record in records:
            haystack = " ".join([record.title, record.last_query, record.last_answer, record.failure_code, *record.document_ids]).lower()
            if needle in haystack:
                matches.append(record)
        return matches[: max(1, min(int(limit), 200))]

    def export(self, thread_id: str, *, format: str = "json", workspace_id: str | None = None, trace: list[Mapping[str, Any]] | None = None) -> dict[str, Any] | str:
        record = self.get(thread_id, workspace_id=workspace_id)
        if record is None:
            raise KeyError("session_not_found")
        export_format = str(format or "json").lower()
        payload = {
            "schema_version": "1.0",
            "session": record.to_dict(),
            "trace": [_redact(dict(item)) for item in (trace or [])],
            "evidence_ids": list(record.evidence_ids),
        }
        if export_format == "json":
            return payload
        if export_format == "markdown":
            quality = ", ".join(f"{key}={value:g}" for key, value in record.quality.items()) or "无"
            lines = [
                f"# {record.title or record.thread_id}", "",
                f"- 会话 ID：`{record.thread_id}`", f"- 状态：{record.status}",
                f"- 更新时间：{record.updated_at}", f"- 文档：{', '.join(record.document_ids) or '无'}",
                f"- 质量：{quality}", "", "## 问题", "", record.last_query or "（无）",
                "", "## 答案", "", record.last_answer or "（无）", "", "## 证据引用", "",
                *[f"- `{evidence_id}`" for evidence_id in record.evidence_ids],
            ]
            return "\n".join(lines) + "\n"
        raise ValueError("unsupported_export_format")

    def replay_payload(self, thread_id: str, *, workspace_id: str | None = None) -> dict[str, Any]:
        record = self.get(thread_id, workspace_id=workspace_id)
        if record is None:
            raise SessionReplayError("session_not_found")
        if not record.replay_eligible:
            raise SessionReplayError("session_not_replayable")
        if not record.replay_request:
            raise SessionReplayError("replay_payload_missing")
        return dict(record.replay_request)


__all__ = ["SessionRecord", "SessionReplayError", "SessionStore", "record_from_chat"]
