"""Monotonic document parsing and indexing progress contracts."""
from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


PHASES = (
    "queued",
    "parsing",
    "table_reconstruction",
    "indexing_lexical",
    "indexing_vector",
    "completed",
    "failed",
)
_PHASE_ORDER = {phase: index for index, phase in enumerate(PHASES)}
_MESSAGES = {
    "queued": "已排队，准备解析文档",
    "parsing": "正在读取文档页面和章节结构",
    "table_reconstruction": "正在恢复表格、单位和跨页关系",
    "indexing_lexical": "正在建立关键词检索索引",
    "indexing_vector": "正在写入向量检索索引",
    "completed": "文档已就绪，可以开始提问",
    "failed": "文档处理失败，请检查文件后重试",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ProgressSnapshot:
    doc_id: str
    phase: str = "queued"
    status: str = "queued"
    progress: float = 0.0
    processed_pages: int = 0
    total_pages: int = 0
    chunk_count: int = 0
    table_count: int = 0
    index_count: int = 0
    started_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    error_code: str = ""
    user_message: str = ""
    retryable: bool = False

    def __post_init__(self) -> None:
        self.doc_id = str(self.doc_id or "").strip()
        if not self.doc_id:
            raise ValueError("doc_id_required")
        if self.phase not in PHASES:
            raise ValueError("invalid_progress_phase")
        self.progress = max(0.0, min(1.0, float(self.progress)))
        self.processed_pages = max(0, int(self.processed_pages))
        self.total_pages = max(0, int(self.total_pages))
        self.user_message = self.user_message or _MESSAGES[self.phase]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ProgressTransitionError(ValueError):
    pass


class ProgressStore:
    """Thread-safe local progress index with monotonic transitions."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._items: dict[str, ProgressSnapshot] = {}
        self._lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
                snapshot = ProgressSnapshot(**payload)
                self._items[snapshot.doc_id] = snapshot
            except (TypeError, ValueError, json.JSONDecodeError):
                continue

    def _append(self, snapshot: ProgressSnapshot) -> None:
        if self.path:
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(snapshot.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")

    def get(self, doc_id: str) -> Optional[ProgressSnapshot]:
        with self._lock:
            return self._items.get(str(doc_id))

    def start(self, doc_id: str, *, total_pages: int = 0) -> ProgressSnapshot:
        with self._lock:
            existing = self._items.get(str(doc_id))
            if existing and existing.status not in {"failed", "queued"}:
                return existing
            snapshot = ProgressSnapshot(doc_id=str(doc_id), phase="queued", status="queued", total_pages=total_pages, retryable=False)
            self._items[snapshot.doc_id] = snapshot
            self._append(snapshot)
            return snapshot

    def update(self, doc_id: str, phase: str, *, status: str = "running", progress: float | None = None, processed_pages: int | None = None, total_pages: int | None = None, chunk_count: int | None = None, table_count: int | None = None, index_count: int | None = None, error_code: str = "", retryable: bool = False, user_message: str = "") -> ProgressSnapshot:
        with self._lock:
            current = self._items.get(str(doc_id))
            if current is None:
                current = self.start(str(doc_id), total_pages=total_pages or 0)
            if phase not in PHASES:
                raise ProgressTransitionError("invalid_progress_phase")
            if current.status == "completed" and phase != "completed":
                return current
            if current.status != "failed" and _PHASE_ORDER[phase] < _PHASE_ORDER[current.phase]:
                raise ProgressTransitionError("progress_phase_regression")
            next_progress = current.progress if progress is None else max(current.progress, float(progress))
            if phase == "completed":
                next_progress = 1.0
            snapshot = ProgressSnapshot(
                doc_id=current.doc_id,
                phase=phase,
                status="completed" if phase == "completed" else ("failed" if phase == "failed" else status),
                progress=next_progress,
                processed_pages=max(current.processed_pages, processed_pages if processed_pages is not None else current.processed_pages),
                total_pages=max(current.total_pages, total_pages if total_pages is not None else current.total_pages),
                chunk_count=max(current.chunk_count, chunk_count if chunk_count is not None else current.chunk_count),
                table_count=max(current.table_count, table_count if table_count is not None else current.table_count),
                index_count=max(current.index_count, index_count if index_count is not None else current.index_count),
                started_at=current.started_at,
                updated_at=_now(),
                error_code=error_code,
                user_message=user_message or _MESSAGES[phase],
                retryable=bool(retryable),
            )
            self._items[current.doc_id] = snapshot
            self._append(snapshot)
            return snapshot

    def fail(self, doc_id: str, error_code: str, *, retryable: bool = True) -> ProgressSnapshot:
        return self.update(doc_id, "failed", status="failed", error_code=str(error_code), retryable=retryable, user_message="文档处理失败，可重新上传或重试")

    def retry(self, doc_id: str) -> ProgressSnapshot:
        with self._lock:
            current = self._items.get(str(doc_id))
            if current is None:
                raise KeyError("document_progress_not_found")
            if current.status != "failed" or not current.retryable:
                return current
            return self.start(current.doc_id, total_pages=current.total_pages)


__all__ = ["PHASES", "ProgressSnapshot", "ProgressStore", "ProgressTransitionError"]
