"""Deterministic offline GRPO-style evaluation with hard evidence gating."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from .grpo_group import GRPOGroup, GRPOGroupDataset, GRPOTrajectory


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


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _metric(trajectory: GRPOTrajectory, name: str, default: float = 0.0) -> float:
    return _number(getattr(trajectory, name, default), default)


@dataclass
class OfflineGRPOConfig:
    policy_version: str = "rule-offline-grpo-v1"
    data_version: str = "grpo-data-v1"
    reward_version: str = "evidence-gate-reward-v1"
    real_model_call: bool = False
    real_grpo_update: bool = False
    rejected_reward: float = -1_000_000.0
    max_token_budget: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TrajectoryEvaluation:
    group_id: str
    trace_id: str
    prompt_hash: str
    scope_key: str
    reward: float
    advantage: float = 0.0
    gate_pass: bool = True
    gate_reasons: List[str] = field(default_factory=list)
    clarification_reward: float = 0.0
    duplicate_action_penalty: float = 0.0
    unsupported_claim_rate: float = 0.0
    scope_leak_rate: float = 0.0
    evidence_ids: List[str] = field(default_factory=list)
    policy_version: str = ""
    data_version: str = ""
    reward_version: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class OfflineGRPOReport:
    group_count: int = 0
    trajectory_count: int = 0
    eligible_trajectory_count: int = 0
    gate_reject_count: int = 0
    gate_reject_rate: float = 0.0
    unsupported_claim_reject_rate: float = 0.0
    scope_leak_reject_rate: float = 0.0
    mean_reward: Optional[float] = None
    advantage_sum: float = 0.0
    clarification_reward: float = 0.0
    duplicate_action_penalty: float = 0.0
    policy_version: str = ""
    data_version: str = ""
    reward_version: str = ""
    real_model_call: bool = False
    real_grpo_update: bool = False
    evaluations: List[TrajectoryEvaluation] = field(default_factory=list)
    rejected_input_count: int = 0
    rejected_input_reasons: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["evaluations"] = [item.to_dict() for item in self.evaluations]
        return payload

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)


class OfflineGRPOEvaluator:
    """Evaluate groups with an evidence gate and group-relative advantages."""

    def __init__(self, *, config: Optional[OfflineGRPOConfig] = None, reward_calculator: Any = None, evidence_gate: Any = None) -> None:
        self.config = config or OfflineGRPOConfig()
        self.reward_calculator = reward_calculator
        self.evidence_gate = evidence_gate
        if self.reward_calculator is None:
            try:
                from .grpo_reward import GRPORewardCalculator

                self.reward_calculator = GRPORewardCalculator()
            except (ImportError, AttributeError):
                self.reward_calculator = None
        if self.evidence_gate is None:
            try:
                from .evidence_reward_gate import EvidenceRewardGate

                self.evidence_gate = EvidenceRewardGate()
            except (ImportError, AttributeError):
                self.evidence_gate = None

    def _fallback_gate(self, trajectory: GRPOTrajectory) -> tuple[bool, List[str]]:
        reasons: List[str] = []
        locator = _metric(trajectory, "citation_locator_valid_rate")
        support = _metric(trajectory, "citation_support_score")
        unsupported = _metric(trajectory, "unsupported_claim_rate")
        if trajectory.unsupported_claim_count > 0 or unsupported > 0:
            reasons.append("unsupported_claim")
        if _metric(trajectory, "scope_leak_rate") > 0:
            reasons.append("scope_leak")
        if trajectory.evidence_ids and locator < 1.0:
            reasons.append("invalid_locator")
        if trajectory.evidence_ids and support < 1.0:
            reasons.append("citation_support")
        if trajectory.token_budget > 0 and trajectory.token_count > trajectory.token_budget:
            reasons.append("token_budget")
        if self.config.max_token_budget > 0 and trajectory.token_count > self.config.max_token_budget:
            reasons.append("token_budget")
        if not trajectory.stop_verified:
            reasons.append("stop_unverified")
        return not reasons, reasons

    def _call_gate(self, trajectory: GRPOTrajectory) -> tuple[bool, List[str]]:
        if self.evidence_gate is None:
            return self._fallback_gate(trajectory)
        for name in ("evaluate", "check", "validate"):
            method = getattr(self.evidence_gate, name, None)
            if not callable(method):
                continue
            try:
                result = method(trajectory)
            except TypeError:
                result = method(trajectory.to_dict())
            payload = _as_dict(result)
            passed = payload.get("passed", payload.get("gate_pass", payload.get("eligible", payload.get("valid", True))))
            reasons = payload.get("reasons", payload.get("gate_reasons", payload.get("reason_codes", [])))
            if isinstance(reasons, str):
                reasons = [reasons]
            return bool(passed), [str(item) for item in (reasons or [])]
        return self._fallback_gate(trajectory)

    def _fallback_reward(self, trajectory: GRPOTrajectory, gate_pass: bool) -> tuple[float, float, float, float]:
        positive = (
            _metric(trajectory, "fact_coverage") * 2.0
            + _metric(trajectory, "document_coverage")
            + _metric(trajectory, "citation_support_score")
            + _metric(trajectory, "table_structure_score") * 0.5
            + _metric(trajectory, "formula_structure_score") * 0.5
            + _metric(trajectory, "tool_success_rate")
            + (0.5 if trajectory.stop_verified else 0.0)
        )
        clarification_reward = 0.5 if trajectory.clarification_correct else 0.0
        action_types = trajectory.action_types
        repeats = max(0, len(action_types) - len(set(action_types)))
        duplicate_penalty = float(repeats) * 0.25
        cost_penalty = 0.0
        if trajectory.token_budget > 0:
            cost_penalty += trajectory.token_count / max(1, trajectory.token_budget)
        cost_penalty += min(1.0, trajectory.latency_ms / 10_000.0)
        raw = positive + clarification_reward - duplicate_penalty - cost_penalty
        return (raw if gate_pass else self.config.rejected_reward), clarification_reward, duplicate_penalty, raw

    def _call_reward(self, trajectory: GRPOTrajectory, gate_pass: bool) -> tuple[float, float, float, float]:
        if self.reward_calculator is None:
            return self._fallback_reward(trajectory, gate_pass)
        for name in ("calculate", "compute", "evaluate"):
            method = getattr(self.reward_calculator, name, None)
            if not callable(method):
                continue
            try:
                result = method(trajectory, gate_pass=gate_pass)
            except TypeError:
                try:
                    result = method(trajectory.to_dict())
                except TypeError:
                    result = method(trajectory)
            payload = _as_dict(result)
            total = payload.get("total_reward", payload.get("reward", payload.get("score")))
            if total is None:
                return self._fallback_reward(trajectory, gate_pass)
            clarification = _number(payload.get("clarification_reward", payload.get("clarification_quality", 0.0)))
            duplicate = _number(payload.get("duplicate_action_penalty", 0.0))
            raw = _number(payload.get("raw_reward", total))
            return _number(total), clarification, duplicate, raw
        return self._fallback_reward(trajectory, gate_pass)

    def evaluate(self, dataset: GRPOGroupDataset | Iterable[GRPOGroup]) -> OfflineGRPOReport:
        if isinstance(dataset, GRPOGroupDataset):
            groups = dataset.groups
            rejected_inputs = dataset.rejected
            report_data = dataset.report
            data_version = dataset.data_version
        else:
            groups = list(dataset)
            rejected_inputs = []
            report_data = None
            data_version = self.config.data_version
        evaluations: List[TrajectoryEvaluation] = []
        for group in groups:
            group_evaluations: List[TrajectoryEvaluation] = []
            for trajectory in sorted(group.trajectories, key=lambda item: item.trace_id):
                gate_pass, reasons = self._call_gate(trajectory)
                reward, clarification, duplicate_penalty, _ = self._call_reward(trajectory, gate_pass)
                group_evaluations.append(
                    TrajectoryEvaluation(
                        group_id=group.group_id,
                        trace_id=trajectory.trace_id,
                        prompt_hash=trajectory.prompt_hash,
                        scope_key=trajectory.scope_key,
                        reward=reward,
                        gate_pass=gate_pass,
                        gate_reasons=list(reasons),
                        clarification_reward=clarification,
                        duplicate_action_penalty=duplicate_penalty,
                        unsupported_claim_rate=max(
                            _metric(trajectory, "unsupported_claim_rate"),
                            1.0 if trajectory.unsupported_claim_count > 0 else 0.0,
                        ),
                        scope_leak_rate=_metric(trajectory, "scope_leak_rate"),
                        evidence_ids=list(trajectory.evidence_ids),
                        policy_version=self.config.policy_version,
                        data_version=data_version,
                        reward_version=self.config.reward_version,
                    )
                )
            accepted = [item.reward for item in group_evaluations if item.gate_pass and math.isfinite(item.reward)]
            baseline = sum(accepted) / len(accepted) if accepted else 0.0
            for item in group_evaluations:
                item.advantage = item.reward - baseline if item.gate_pass else -1.0
                evaluations.append(item)
        total = len(evaluations)
        rejected_count = sum(1 for item in evaluations if not item.gate_pass)
        unsupported_rejected = sum(1 for item in evaluations if not item.gate_pass and "unsupported_claim" in item.gate_reasons)
        scope_rejected = sum(1 for item in evaluations if not item.gate_pass and "scope_leak" in item.gate_reasons)
        rewards = [item.reward for item in evaluations if item.gate_pass and math.isfinite(item.reward)]
        return OfflineGRPOReport(
            group_count=len(groups),
            trajectory_count=total + len(rejected_inputs),
            eligible_trajectory_count=total,
            gate_reject_count=rejected_count,
            gate_reject_rate=(rejected_count / total if total else 0.0),
            unsupported_claim_reject_rate=(unsupported_rejected / total if total else 0.0),
            scope_leak_reject_rate=(scope_rejected / total if total else 0.0),
            mean_reward=(sum(rewards) / len(rewards) if rewards else None),
            advantage_sum=sum(item.advantage for item in evaluations),
            clarification_reward=sum(item.clarification_reward for item in evaluations),
            duplicate_action_penalty=sum(item.duplicate_action_penalty for item in evaluations),
            policy_version=self.config.policy_version,
            data_version=data_version,
            reward_version=self.config.reward_version,
            real_model_call=bool(self.config.real_model_call),
            real_grpo_update=bool(self.config.real_grpo_update),
            evaluations=evaluations,
            rejected_input_count=len(rejected_inputs),
            rejected_input_reasons=(report_data.reason_counts if report_data is not None else {}),
        )

    def replay(self, dataset: GRPOGroupDataset | Iterable[GRPOGroup]) -> OfflineGRPOReport:
        return self.evaluate(dataset)


def evaluate_groups(groups: Iterable[GRPOGroup], *, config: Optional[OfflineGRPOConfig] = None) -> OfflineGRPOReport:
    return OfflineGRPOEvaluator(config=config).evaluate(list(groups))


__all__ = ["OfflineGRPOConfig", "TrajectoryEvaluation", "OfflineGRPOReport", "OfflineGRPOEvaluator", "evaluate_groups"]
