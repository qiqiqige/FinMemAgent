"""Structured contracts for tool-selection trajectories.

The objects in this module describe agent actions and their audit metadata. They
contain no model-specific prompt format so the same records can feed validation,
JSONL dataset generation, and shadow evaluation.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional


ACTION_TYPES = {
    "search_bm25",
    "search_vector",
    "search_structured",
    "expand_doc",
    "refill_parent",
    "read_table",
    "calculate",
    "verify_citation",
    "clarify",
    "stop",
}
RESULT_STATUSES = {"succeeded", "empty", "failed", "timeout"}
TRAJECTORY_SOURCES = {"live_trace", "synthetic", "replay", "human_review", "weak_label", "official_anchor"}
ELIGIBILITY_VALUES = {"training_gold", "training_candidate", "analysis_only", "rejected"}


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _unique(values: Iterable[Any]) -> List[str]:
    result: List[str] = []
    seen = set()
    for value in values:
        text = _clean(value)
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


@dataclass
class ToolAction:
    trace_id: str
    thread_id: str
    step_id: str
    agent_role: str
    observation_digest: str = ""
    action_type: str = ""
    tool_name: str = ""
    arguments: Dict[str, Any] = field(default_factory=dict)
    scope_key: str = ""
    evidence_ids: List[str] = field(default_factory=list)
    token_budget_before: int = 0
    token_budget_after: int = 0
    latency_ms: float = 0.0
    result_status: str = "succeeded"
    failure_code: str = ""
    next_action: str = ""
    stop_reason: str = ""
    evidence_quality_gate: bool = False
    citation_locator_valid_rate: Optional[float] = None
    citation_support_rate: Optional[float] = None
    unsupported_claim_rate: Optional[float] = None
    scope_leak_rate: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.trace_id = _clean(self.trace_id)
        self.thread_id = _clean(self.thread_id)
        self.step_id = _clean(self.step_id)
        self.agent_role = _clean(self.agent_role)
        self.observation_digest = _clean(self.observation_digest)
        self.action_type = _clean(self.action_type).lower()
        self.tool_name = _clean(self.tool_name)
        self.arguments = dict(self.arguments or {})
        self.scope_key = _clean(self.scope_key)
        self.evidence_ids = _unique(self.evidence_ids)
        self.token_budget_before = max(0, int(self.token_budget_before or 0))
        self.token_budget_after = max(0, int(self.token_budget_after or 0))
        self.latency_ms = max(0.0, float(self.latency_ms or 0.0))
        self.result_status = _clean(self.result_status).lower()
        self.failure_code = _clean(self.failure_code)
        self.next_action = _clean(self.next_action).lower()
        self.stop_reason = _clean(self.stop_reason)
        self.evidence_quality_gate = bool(self.evidence_quality_gate)
        for name in ("citation_locator_valid_rate", "citation_support_rate", "unsupported_claim_rate", "scope_leak_rate"):
            value = getattr(self, name)
            if value is not None:
                setattr(self, name, max(0.0, min(1.0, float(value))))
        self.metadata = dict(self.metadata or {})

    @property
    def is_stop(self) -> bool:
        return self.action_type == "stop"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ToolAction":
        return cls(**dict(payload))


@dataclass
class TrajectoryRecord:
    trajectory_id: str
    question_hash: str
    dataset_version: str
    source: str
    eligibility: str = "training_candidate"
    is_training_gold: bool = False
    actions: List[ToolAction] = field(default_factory=list)
    final_scope: Dict[str, Any] = field(default_factory=dict)
    unsupported_claim_rate: Optional[float] = None
    citation_support_rate: Optional[float] = None
    citation_locator_valid_rate: Optional[float] = None
    scope_leak_rate: Optional[float] = None
    tool_success_rate: Optional[float] = None
    token_cost: int = 0
    latency_ms: float = 0.0
    human_preference: Optional[str] = None
    review_notes: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.trajectory_id = _clean(self.trajectory_id)
        self.question_hash = _clean(self.question_hash)
        self.dataset_version = _clean(self.dataset_version)
        self.source = _clean(self.source).lower()
        self.eligibility = _clean(self.eligibility).lower()
        if not isinstance(self.actions, list):
            self.actions = list(self.actions or [])
        self.actions = [action if isinstance(action, ToolAction) else ToolAction.from_dict(action) for action in self.actions]
        self.final_scope = dict(self.final_scope or {})
        for name in ("unsupported_claim_rate", "citation_support_rate", "citation_locator_valid_rate", "scope_leak_rate", "tool_success_rate"):
            value = getattr(self, name)
            if value is not None:
                setattr(self, name, max(0.0, min(1.0, float(value))))
        self.token_cost = max(0, int(self.token_cost or 0))
        self.latency_ms = max(0.0, float(self.latency_ms or 0.0))
        self.human_preference = _clean(self.human_preference) or None
        self.review_notes = _clean(self.review_notes)
        self.metadata = dict(self.metadata or {})

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["actions"] = [action.to_dict() for action in self.actions]
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "TrajectoryRecord":
        return cls(**dict(payload))

    @property
    def last_action(self) -> Optional[ToolAction]:
        return self.actions[-1] if self.actions else None


@dataclass
class ValidationIssue:
    code: str
    message: str
    severity: str = "error"
    step_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TrajectoryValidationResult:
    valid: bool
    eligible: bool
    is_training_gold: bool
    issues: List[ValidationIssue] = field(default_factory=list)
    normalized: Optional[TrajectoryRecord] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "eligible": self.eligible,
            "is_training_gold": self.is_training_gold,
            "issues": [issue.to_dict() for issue in self.issues],
            "normalized": self.normalized.to_dict() if self.normalized else None,
        }


__all__ = [
    "ACTION_TYPES",
    "RESULT_STATUSES",
    "TRAJECTORY_SOURCES",
    "ELIGIBILITY_VALUES",
    "ToolAction",
    "TrajectoryRecord",
    "ValidationIssue",
    "TrajectoryValidationResult",
]
