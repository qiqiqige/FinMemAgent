from __future__ import annotations

"""Read-only audit boundary for the original FinMemAgent repository.

The new runtime lives in this same Git repository and never imports the legacy
PipelineService. This adapter records repository facts and exposes a deterministic
migration plan for diagnostics only.
"""

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_UPSTREAM_ROOT = PROJECT_ROOT


@dataclass(frozen=True)
class FinMemAgentBridge:
    upstream_root: Path = DEFAULT_UPSTREAM_ROOT
    index_path: Path | None = None

    def __post_init__(self) -> None:
        supplied_root = Path(self.upstream_root).expanduser()
        root = supplied_root if supplied_root.is_absolute() else PROJECT_ROOT / supplied_root
        # Backward-compatible callers may still pass the old nested path. The
        # canonical main repository is now the project root.
        if not root.exists() and root.name == "FinMemAgent":
            root = PROJECT_ROOT
        object.__setattr__(self, "upstream_root", root.resolve())
        if self.index_path is None:
            configured = os.getenv("FINMEM_INDEX_PATH", "")
            path = Path(configured).expanduser() if configured else root / "index_store" / "financeagent.sqlite"
        else:
            path = Path(self.index_path).expanduser()
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        object.__setattr__(self, "index_path", path.resolve())

    @property
    def present(self) -> bool:
        return self.upstream_root.is_dir() and (self.upstream_root / ".git").exists()

    def commit(self) -> str | None:
        if not self.present:
            return None
        try:
            return subprocess.check_output(
                ["git", "-C", str(self.upstream_root), "rev-parse", "HEAD"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            return None

    def health(self) -> dict[str, Any]:
        return {
            "present": self.present,
            "root": str(self.upstream_root),
            "commit": self.commit(),
            "legacy_pipeline_present": (self.upstream_root / "backend" / "services" / "pipeline_service.py").exists(),
            "retriever_reference_present": (self.upstream_root / "agent" / "retrieval" / "retriever.py").exists(),
            "index_exists": bool(self.index_path and self.index_path.exists()),
            "index_path": str(self.index_path),
            "runtime_policy": "read_only_baseline",
        }

    def plan(self, query: str, doc_ids: list[str] | None = None, token_budget: int = 4000) -> dict[str, Any]:
        query = query.strip()
        task_type = "evidence_qa"
        if any(word in query for word in ("比较", "对比", "分别", "跨文档")):
            task_type = "cross_document_comparison"
        elif any(word in query for word in ("表", "数值", "同比", "增长", "现金流", "研发投入")):
            task_type = "table_or_calculation"
        return {
            "status": "dry_run",
            "upstream_commit": self.commit(),
            "task_type": task_type,
            "doc_ids": list(doc_ids or []),
            "token_budget": token_budget,
            "stages": [
                {"agent": "planner", "evidence": "problem decomposition and task type"},
                {"agent": "document_agent", "evidence": "layout and table failure modes"},
                {"agent": "retrieval_agent", "evidence": "atomic predicate and document coverage ideas"},
                {"agent": "table_analyst", "evidence": "financial rows and unit consistency requirements"},
                {"agent": "verifier", "evidence": "citation and contradiction checks"},
                {"agent": "memory_agent", "evidence": "compression and budget observations"},
                {"agent": "synthesizer", "evidence": "answer normalization and release gates"},
            ],
            "execution_note": "只读取上游审计事实，不调用或复用上游运行时",
        }
