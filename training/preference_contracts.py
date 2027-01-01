"""Auditable preference-pair contracts for DPO/KTO experiments.

The contracts intentionally keep model-training concerns separate from runtime
Agent state. A preference pair is valid only when both candidates refer to the
same prompt and retrieval snapshot and the chosen candidate passes evidence
quality gates.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _rate(value: Any) -> Optional[float]:
    if value is None:
        return None
    return max(0.0, min(1.0, _float(value)))


def _mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if hasattr(value, "model_dump"):
        try:
            return value.model_dump(mode="json")
        except TypeError:
            return value.model_dump()
    return vars(value)


def _ids(values: Iterable[Any]) -> List[str]:
    result: List[str] = []
    seen = set()
    for value in values or []:
        item = _text(value)
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


@dataclass
class PreferenceCandidate:
    """One complete action trajectory in a preference pair."""

    candidate_id: str
    action_sequence: List[Dict[str, Any]] = field(default_factory=list)
    evidence_ids: List[str] = field(default_factory=list)
    fact_ids: List[str] = field(default_factory=list)
    scope_key: str = ""
    retrieval_snapshot_id: str = ""
    token_count: int = 0
    token_budget: int = 0
    latency_ms: float = 0.0
    unsupported_claim_count: int = 0
    unsupported_claim_rate: Optional[float] = None
    citation_support_score: Optional[float] = None
    citation_locator_valid_rate: Optional[float] = None
    scope_leak_rate: Optional[float] = None
    invalid_locator_count: int = 0
    safety_bypass: bool = False
    stop_completed: bool = False
    failure_code: str = ""
    final_text: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.candidate_id = _text(self.candidate_id)
        self.action_sequence = [dict(_mapping(action)) for action in (self.action_sequence or [])]
        self.evidence_ids = _ids(self.evidence_ids)
        self.fact_ids = _ids(self.fact_ids)
        self.scope_key = _text(self.scope_key)
        self.retrieval_snapshot_id = _text(self.retrieval_snapshot_id)
        self.token_count = max(0, int(self.token_count or 0))
        self.token_budget = max(0, int(self.token_budget or 0))
        self.latency_ms = max(0.0, _float(self.latency_ms))
        self.unsupported_claim_count = max(0, int(self.unsupported_claim_count or 0))
        self.unsupported_claim_rate = _rate(self.unsupported_claim_rate)
        self.citation_support_score = _rate(self.citation_support_score)
        self.citation_locator_valid_rate = _rate(self.citation_locator_valid_rate)
        self.scope_leak_rate = _rate(self.scope_leak_rate)
        self.invalid_locator_count = max(0, int(self.invalid_locator_count or 0))
        self.safety_bypass = bool(self.safety_bypass)
        self.stop_completed = bool(self.stop_completed)
        self.failure_code = _text(self.failure_code)
        self.final_text = _text(self.final_text)
        self.metadata = dict(self.metadata or {})

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "PreferenceCandidate":
        raw = dict(payload)
        if "action_sequence" not in raw:
            raw["action_sequence"] = raw.pop("actions", raw.pop("steps", [])) or []
        if "retrieval_snapshot_id" not in raw:
            raw["retrieval_snapshot_id"] = raw.pop("snapshot_id", "")
        if "token_count" not in raw:
            raw["token_count"] = raw.pop("token_cost", raw.pop("tokens", 0))
        if "unsupported_claim_count" not in raw:
            raw["unsupported_claim_count"] = raw.pop("unsupported_claims", 0)
        return cls(**raw)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def has_unsupported_claims(self) -> bool:
        return self.unsupported_claim_count > 0 or (self.unsupported_claim_rate is not None and self.unsupported_claim_rate > 0.0)

    @property
    def has_scope_leak(self) -> bool:
        return self.scope_leak_rate is not None and self.scope_leak_rate > 0.0

    @property
    def action_types(self) -> List[str]:
        return [_text(action.get("action_type") or action.get("tool_name")).lower() for action in self.action_sequence]


@dataclass
class PreferencePair:
    """Two aligned candidates with an auditable preference label."""

    pair_id: str
    prompt_hash: str
    task_type: str
    chosen: PreferenceCandidate
    rejected: PreferenceCandidate
    source: str = "human_review"
    confidence: Optional[float] = None
    is_training_gold: bool = False
    eligibility: str = "training_candidate"
    retrieval_snapshot_id: str = ""
    dataset_version: str = ""
    review_notes: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.pair_id = _text(self.pair_id)
        self.prompt_hash = _text(self.prompt_hash)
        self.task_type = _text(self.task_type).lower()
        if not isinstance(self.chosen, PreferenceCandidate):
            self.chosen = PreferenceCandidate.from_dict(self.chosen)
        if not isinstance(self.rejected, PreferenceCandidate):
            self.rejected = PreferenceCandidate.from_dict(self.rejected)
        self.source = _text(self.source).lower()
        self.confidence = _rate(self.confidence)
        self.is_training_gold = bool(self.is_training_gold)
        self.eligibility = _text(self.eligibility).lower()
        self.retrieval_snapshot_id = _text(self.retrieval_snapshot_id)
        self.dataset_version = _text(self.dataset_version)
        self.review_notes = _text(self.review_notes)
        self.metadata = dict(self.metadata or {})

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "PreferencePair":
        return cls(**dict(payload))

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["chosen"] = self.chosen.to_dict()
        payload["rejected"] = self.rejected.to_dict()
        return payload

    @property
    def aligned(self) -> bool:
        if not self.prompt_hash or not self.chosen.candidate_id or not self.rejected.candidate_id:
            return False
        pair_snapshot = self.retrieval_snapshot_id
        chosen_snapshot = self.chosen.retrieval_snapshot_id
        rejected_snapshot = self.rejected.retrieval_snapshot_id
        snapshots = {snapshot for snapshot in (pair_snapshot, chosen_snapshot, rejected_snapshot) if snapshot}
        return len(snapshots) <= 1 and self.chosen.scope_key == self.rejected.scope_key


@dataclass
class PreferenceGateResult:
    eligible: bool
    chosen_pass: bool
    rejected_diagnostic_pass: bool
    issues: List[Dict[str, str]] = field(default_factory=list)

    @property
    def reason_codes(self) -> List[str]:
        return [issue["code"] for issue in self.issues]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PreferenceDatasetReport:
    pair_count: int = 0
    eligible_pair_count: int = 0
    weak_label_rejected: int = 0
    alignment_rejected: int = 0
    chosen_gate_failed: int = 0
    rejected_diagnostic_failed: int = 0
    duplicate_rejected: int = 0
    reason_counts: Dict[str, int] = field(default_factory=dict)

    def add_reasons(self, reasons: Iterable[str]) -> None:
        for reason in reasons:
            self.reason_counts[reason] = self.reason_counts.get(reason, 0) + 1

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


__all__ = ["PreferenceCandidate", "PreferencePair", "PreferenceGateResult", "PreferenceDatasetReport"]

