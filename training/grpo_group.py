"""Scope-aligned trajectory groups for offline GRPO evaluation.

The builder keeps the grouping key explicit so an advantage calculation never
compares candidates from different retrieval snapshots or entity scopes.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


BLOCKED_SOURCES = {"weak_label", "official_anchor", "deepseek_review"}
ALLOWED_ELIGIBILITY = {"training_gold", "training_candidate", "eligible", "training"}


def _as_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    if hasattr(value, "model_dump"):
        try:
            return dict(value.model_dump(mode="json"))
        except TypeError:
            return dict(value.model_dump())
    if hasattr(value, "__dict__"):
        return {key: item for key, item in vars(value).items() if not key.startswith("_")}
    return {}


def _pick(payload: Mapping[str, Any], *names: str, default: Any = None) -> Any:
    for name in names:
        value = payload.get(name)
        if value is not None and value != "":
            return value
    return default


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    output: List[str] = []
    seen = set()
    for item in value:
        if isinstance(item, Mapping):
            item = _pick(item, "evidence_id", "fact_id", "id", default="")
        item = _text(item)
        if item and item not in seen:
            seen.add(item)
            output.append(item)
    return output


def _prompt_hash(payload: Mapping[str, Any]) -> str:
    value = _pick(payload, "prompt_hash", "question_hash", default="")
    if value:
        return _text(value)
    prompt = _text(_pick(payload, "prompt", "question", "query", default=""))
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest() if prompt else ""


def _scope_key(value: Any) -> str:
    if isinstance(value, Mapping):
        value = json.dumps(dict(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return _text(value)


@dataclass
class GRPOTrajectory:
    trace_id: str
    prompt_hash: str
    retrieval_snapshot_id: str
    scope_key: str
    action_sequence: List[Dict[str, Any]] = field(default_factory=list)
    evidence_ids: List[str] = field(default_factory=list)
    fact_ids: List[str] = field(default_factory=list)
    source: str = ""
    is_training_gold: bool = False
    eligibility: str = ""
    token_count: int = 0
    token_budget: int = 0
    latency_ms: float = 0.0
    citation_locator_valid_rate: Optional[float] = None
    citation_support_score: Optional[float] = None
    unsupported_claim_count: int = 0
    unsupported_claim_rate: Optional[float] = None
    scope_leak_rate: Optional[float] = None
    fact_coverage: float = 0.0
    document_coverage: float = 0.0
    table_structure_score: float = 0.0
    formula_structure_score: float = 0.0
    tool_success_rate: float = 0.0
    clarification_correct: bool = False
    stop_completed: bool = False
    stop_verified: bool = False
    failure_code: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, value: Any) -> "GRPOTrajectory":
        payload = _as_dict(value)
        actions = _pick(payload, "action_sequence", "actions", "steps", default=[])
        normalized_actions: List[Dict[str, Any]] = []
        for action in actions or []:
            normalized_actions.append(_as_dict(action) if not isinstance(action, str) else {"action_type": action})
        evidence = _pick(payload, "evidence_ids", default=None)
        if evidence is None:
            evidence = _pick(payload, "evidence", default=[])
        fact_ids = _pick(payload, "fact_ids", "facts", default=[])
        token_count = _pick(payload, "token_count", "token_cost", "tokens", default=0)
        token_budget = _pick(payload, "token_budget", "max_token_budget", default=0)
        source = _text(_pick(payload, "source", "record_source", default=""))
        eligibility = _text(_pick(payload, "eligibility", "training_eligibility", default=""))
        stop_completed = bool(_pick(payload, "stop_completed", "completed_stop", default=False))
        stop_verified = bool(_pick(payload, "stop_verified", "verified_stop", default=False))
        if not stop_verified:
            stop_verified = any(_text(action.get("action_type", "")).lower() == "stop" for action in normalized_actions)
        if not stop_completed:
            stop_completed = any(_text(action.get("action_type", "")).lower() == "stop" for action in normalized_actions)
        trace_id = _text(_pick(payload, "trace_id", "trajectory_id", "id", default=""))
        prompt_hash = _prompt_hash(payload)
        snapshot = _text(_pick(payload, "retrieval_snapshot_id", "snapshot_id", "retrieval_snapshot", default=""))
        scope = _scope_key(_pick(payload, "scope_key", "scope", "entity_scope", default=""))
        if not trace_id:
            trace_id = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]
        return cls(
            trace_id=trace_id,
            prompt_hash=prompt_hash,
            retrieval_snapshot_id=snapshot,
            scope_key=scope,
            action_sequence=normalized_actions,
            evidence_ids=_list(evidence),
            fact_ids=_list(fact_ids),
            source=source,
            is_training_gold=bool(_pick(payload, "is_training_gold", "training_gold", default=False)),
            eligibility=eligibility,
            token_count=max(0, _int(token_count)),
            token_budget=max(0, _int(token_budget)),
            latency_ms=max(0.0, _float(_pick(payload, "latency_ms", "latency", default=0.0))),
            citation_locator_valid_rate=_pick(payload, "citation_locator_valid_rate", "locator_valid_rate"),
            citation_support_score=_pick(payload, "citation_support_score", "citation_support_rate", "support_score"),
            unsupported_claim_count=max(0, _int(_pick(payload, "unsupported_claim_count", default=0))),
            unsupported_claim_rate=_pick(payload, "unsupported_claim_rate"),
            scope_leak_rate=_pick(payload, "scope_leak_rate"),
            fact_coverage=max(0.0, min(1.0, _float(_pick(payload, "fact_coverage", "fact_coverage_rate", default=0.0)))),
            document_coverage=max(0.0, min(1.0, _float(_pick(payload, "document_coverage", "document_coverage_rate", default=0.0)))),
            table_structure_score=max(0.0, min(1.0, _float(_pick(payload, "table_structure_score", "table_structure", default=0.0)))),
            formula_structure_score=max(0.0, min(1.0, _float(_pick(payload, "formula_structure_score", "formula_structure", default=0.0)))),
            tool_success_rate=max(0.0, min(1.0, _float(_pick(payload, "tool_success_rate", "tool_success", default=0.0)))),
            clarification_correct=bool(_pick(payload, "clarification_correct", "clarification_success", default=False)),
            stop_completed=stop_completed,
            stop_verified=stop_verified,
            failure_code=_text(_pick(payload, "failure_code", default="")),
            metadata=dict(_pick(payload, "metadata", default={}) or {}),
        )

    @property
    def group_key(self) -> Tuple[str, str, str]:
        return self.prompt_hash, self.retrieval_snapshot_id, self.scope_key

    @property
    def action_types(self) -> List[str]:
        return [_text(item.get("action_type", item.get("type", ""))).lower() for item in self.action_sequence]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GRPOGroup:
    group_id: str
    prompt_hash: str
    retrieval_snapshot_id: str
    scope_key: str
    trajectories: List[GRPOTrajectory] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group_id": self.group_id,
            "prompt_hash": self.prompt_hash,
            "retrieval_snapshot_id": self.retrieval_snapshot_id,
            "scope_key": self.scope_key,
            "trajectories": [item.to_dict() for item in self.trajectories],
        }


@dataclass
class GRPOGroupReport:
    input_count: int = 0
    trajectory_count: int = 0
    group_count: int = 0
    eligible_trajectory_count: int = 0
    rejected_count: int = 0
    mixed_scope_rejected: int = 0
    weak_label_rejected: int = 0
    duplicate_rejected: int = 0
    reason_counts: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GRPOGroupDataset:
    groups: List[GRPOGroup] = field(default_factory=list)
    rejected: List[Dict[str, Any]] = field(default_factory=list)
    report: GRPOGroupReport = field(default_factory=GRPOGroupReport)
    data_version: str = "grpo-data-v1"

    @property
    def trajectories(self) -> List[GRPOTrajectory]:
        return [item for group in self.groups for item in group.trajectories]

    def summary(self) -> Dict[str, Any]:
        result = self.report.to_dict()
        result["data_version"] = self.data_version
        return result

    def to_replay_rows(self) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        for group in self.groups:
            for trajectory in group.trajectories:
                rows.append({"group_id": group.group_id, "trajectory": trajectory.to_dict()})
        return rows


class GRPOGroupBuilder:
    def __init__(self, *, data_version: str = "grpo-data-v1") -> None:
        self.data_version = data_version

    @staticmethod
    def _reject(report: GRPOGroupReport, rejected: List[Dict[str, Any]], trajectory: GRPOTrajectory, reason: str) -> None:
        report.rejected_count += 1
        report.reason_counts[reason] = report.reason_counts.get(reason, 0) + 1
        if reason in {"weak_label", "official_anchor"}:
            report.weak_label_rejected += 1
        if reason == "mixed_scope":
            report.mixed_scope_rejected += 1
        if reason == "duplicate_trace":
            report.duplicate_rejected += 1
        rejected.append({"trace_id": trajectory.trace_id, "reason": reason, "trajectory": trajectory.to_dict()})

    def build(self, records: Iterable[Any]) -> GRPOGroupDataset:
        normalized = [GRPOTrajectory.from_mapping(item) for item in records]
        report = GRPOGroupReport(input_count=len(normalized), trajectory_count=len(normalized))
        rejected: List[Dict[str, Any]] = []
        accepted: List[GRPOTrajectory] = []
        seen_trace_ids = set()
        by_prompt_snapshot: Dict[Tuple[str, str], set[str]] = {}
        for trajectory in normalized:
            if trajectory.trace_id in seen_trace_ids:
                self._reject(report, rejected, trajectory, "duplicate_trace")
                continue
            seen_trace_ids.add(trajectory.trace_id)
            if trajectory.source in BLOCKED_SOURCES:
                self._reject(report, rejected, trajectory, trajectory.source)
                continue
            if not trajectory.prompt_hash:
                self._reject(report, rejected, trajectory, "prompt_missing")
                continue
            if not trajectory.retrieval_snapshot_id:
                self._reject(report, rejected, trajectory, "retrieval_snapshot_missing")
                continue
            if not trajectory.scope_key:
                self._reject(report, rejected, trajectory, "scope_missing")
                continue
            if trajectory.eligibility and trajectory.eligibility not in ALLOWED_ELIGIBILITY:
                self._reject(report, rejected, trajectory, "ineligible")
                continue
            if not trajectory.is_training_gold and trajectory.eligibility not in ALLOWED_ELIGIBILITY:
                self._reject(report, rejected, trajectory, "not_training_eligible")
                continue
            by_prompt_snapshot.setdefault((trajectory.prompt_hash, trajectory.retrieval_snapshot_id), set()).add(trajectory.scope_key)
            accepted.append(trajectory)
        mixed_keys = {key for key, scopes in by_prompt_snapshot.items() if len(scopes) > 1}
        if mixed_keys:
            retained: List[GRPOTrajectory] = []
            for trajectory in accepted:
                if (trajectory.prompt_hash, trajectory.retrieval_snapshot_id) in mixed_keys:
                    self._reject(report, rejected, trajectory, "mixed_scope")
                else:
                    retained.append(trajectory)
            accepted = retained
        grouped: Dict[Tuple[str, str, str], List[GRPOTrajectory]] = {}
        for trajectory in accepted:
            grouped.setdefault(trajectory.group_key, []).append(trajectory)
        groups: List[GRPOGroup] = []
        for key in sorted(grouped):
            prompt_hash, snapshot, scope = key
            group_id = hashlib.sha256("|".join(key).encode("utf-8")).hexdigest()[:16]
            ordered = sorted(grouped[key], key=lambda item: item.trace_id)
            groups.append(GRPOGroup(group_id, prompt_hash, snapshot, scope, ordered))
        report.group_count = len(groups)
        report.eligible_trajectory_count = sum(len(group.trajectories) for group in groups)
        return GRPOGroupDataset(groups=groups, rejected=rejected, report=report, data_version=self.data_version)


__all__ = ["GRPOTrajectory", "GRPOGroup", "GRPOGroupDataset", "GRPOGroupBuilder", "GRPOGroupReport"]
