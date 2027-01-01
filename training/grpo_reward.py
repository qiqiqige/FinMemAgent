"""Explainable reward calculation for offline GRPO trajectory replay."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from .evidence_reward_gate import EvidenceGateConfig, EvidenceGateResult, EvidenceRewardGate


def _as_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    for method in ("to_dict", "model_dump"):
        if hasattr(value, method):
            fn = getattr(value, method)
            try:
                result = fn(mode="json") if method == "model_dump" else fn()
            except TypeError:
                result = fn()
            if isinstance(result, Mapping):
                return dict(result)
    if hasattr(value, "__dict__"):
        return {key: item for key, item in vars(value).items() if not key.startswith("_")}
    return {}


def _get(value: Any, *names: str, default: Any = None) -> Any:
    mapping = _as_dict(value)
    for name in names:
        if name in mapping and mapping[name] is not None:
            return mapping[name]
        direct = getattr(value, name, None)
        if direct is not None:
            return direct
    return default


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _rate(value: Any) -> float:
    return max(0.0, min(1.0, _number(value, 0.0)))


def _actions(trajectory: Any) -> List[Dict[str, Any]]:
    raw = _get(trajectory, "actions", "action_sequence", "steps", default=[]) or []
    return [_as_dict(item) for item in raw]


def _action_type(action: Mapping[str, Any]) -> str:
    return str(action.get("action_type") or action.get("tool_name") or "").strip().lower()


@dataclass
class RewardWeights:
    fact_coverage: float = 2.0
    document_coverage: float = 1.0
    citation_support: float = 2.0
    table_formula_structure: float = 0.75
    clarification_quality: float = 1.0
    stop_correctness: float = 1.0
    tool_success: float = 0.5
    token_cost: float = 0.5
    latency: float = 0.25
    duplicate_action: float = 0.5
    unsupported_claim: float = 5.0
    scope_leak: float = 5.0
    invalid_tool: float = 1.0

    def to_dict(self) -> Dict[str, float]:
        return asdict(self)


@dataclass
class RewardBreakdown:
    trace_id: str = ""
    prompt_hash: str = ""
    policy_version: str = ""
    data_version: str = ""
    reward_version: str = "evidence-gate-v1"
    evidence_ids: List[str] = field(default_factory=list)
    fact_coverage: float = 0.0
    document_coverage: float = 0.0
    citation_support: float = 0.0
    table_formula_structure: float = 0.0
    clarification_quality: float = 0.0
    stop_correctness: float = 0.0
    tool_success: float = 0.0
    token_cost_penalty: float = 0.0
    latency_penalty: float = 0.0
    duplicate_action_penalty: float = 0.0
    unsupported_claim_penalty: float = 0.0
    scope_leak_penalty: float = 0.0
    invalid_tool_penalty: float = 0.0
    soft_reward: float = 0.0
    reward: float = 0.0
    hard_gate_rejected: bool = False
    fallback: bool = False
    gate_reasons: List[str] = field(default_factory=list)
    gate: Optional[EvidenceGateResult] = None

    @property
    def final_reward(self) -> float:
        return self.reward

    @property
    def gate_pass(self) -> bool:
        return not self.hard_gate_rejected

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["gate"] = self.gate.to_dict() if self.gate else None
        payload["final_reward"] = self.final_reward
        payload["gate_pass"] = self.gate_pass
        payload["total_reward"] = self.reward
        payload["raw_reward"] = self.soft_reward
        return payload


class GRPORewardCalculator:
    """Compute a reward breakdown and enforce the evidence hard gate."""

    def __init__(self, *, weights: Optional[RewardWeights] = None, gate: Optional[EvidenceRewardGate] = None, reject_reward: float = -1_000_000.0) -> None:
        self.weights = weights or RewardWeights()
        self.gate = gate or EvidenceRewardGate(EvidenceGateConfig())
        self.reject_reward = float(reject_reward)

    def calculate(self, trajectory: Any) -> RewardBreakdown:
        actions = _actions(trajectory)
        gate = self.gate.evaluate(trajectory)
        fact_coverage = _rate(_get(trajectory, "fact_coverage", "fact_coverage_rate", default=0.0))
        document_coverage = _rate(_get(trajectory, "document_coverage", "document_coverage_rate", default=0.0))
        citation_support = gate.citation_support_rate
        table_score = _rate(_get(trajectory, "table_formula_structure", "table_structure_score", "formula_structure_score", "table_structure_complete_rate", default=0.0))
        clarification = _rate(_get(trajectory, "clarification_quality", default=1.0 if _get(trajectory, "clarification_correct", default=False) else 0.0))
        stop_correct = _rate(_get(trajectory, "stop_correctness", default=1.0 if gate.passed and any(_action_type(action) == "stop" for action in actions) else 0.0))
        tool_success = _rate(_get(trajectory, "tool_success_rate", "tool_success", default=0.0))
        token_count = max(0.0, _number(_get(trajectory, "token_count", "token_cost", "tokens", default=0.0)))
        token_budget = max(1.0, _number(_get(trajectory, "token_budget", default=gate.token_budget or 4000)))
        token_penalty = min(1.0, token_count / token_budget)
        latency_penalty = min(1.0, max(0.0, _number(_get(trajectory, "latency_ms", default=0.0))) / 1000.0)
        types = [_action_type(action) for action in actions]
        duplicate_count = len(types) - len(set(types)) if types else 0
        duplicate_penalty = min(1.0, max(0, duplicate_count) / max(1, len(types)))
        unsupported_penalty = max(gate.unsupported_claim_rate, _rate(_get(trajectory, "unsupported_claim_rate", default=0.0)))
        scope_penalty = max(gate.scope_leak_rate, _rate(_get(trajectory, "scope_leak_rate", default=0.0)))
        failed_count = sum(1 for action in actions if str(action.get("result_status", "")).lower() in {"failed", "timeout"} or action.get("failure_code"))
        invalid_tool_penalty = min(1.0, failed_count / max(1, len(actions)))
        weights = self.weights
        soft_reward = (
            weights.fact_coverage * fact_coverage
            + weights.document_coverage * document_coverage
            + weights.citation_support * citation_support
            + weights.table_formula_structure * table_score
            + weights.clarification_quality * clarification
            + weights.stop_correctness * stop_correct
            + weights.tool_success * tool_success
            - weights.token_cost * token_penalty
            - weights.latency * latency_penalty
            - weights.duplicate_action * duplicate_penalty
            - weights.unsupported_claim * unsupported_penalty
            - weights.scope_leak * scope_penalty
            - weights.invalid_tool * invalid_tool_penalty
        )
        rejected = not gate.passed
        return RewardBreakdown(
            trace_id=str(_get(trajectory, "trace_id", "trajectory_id", default="") or ""),
            prompt_hash=str(_get(trajectory, "prompt_hash", "question_hash", default="") or ""),
            policy_version=str(_get(trajectory, "policy_version", default="") or ""),
            data_version=str(_get(trajectory, "data_version", "dataset_version", default="") or ""),
            reward_version=str(_get(trajectory, "reward_version", default="evidence-gate-v1") or "evidence-gate-v1"),
            evidence_ids=list(gate.evidence_ids),
            fact_coverage=fact_coverage,
            document_coverage=document_coverage,
            citation_support=citation_support,
            table_formula_structure=table_score,
            clarification_quality=clarification,
            stop_correctness=stop_correct,
            tool_success=tool_success,
            token_cost_penalty=token_penalty,
            latency_penalty=latency_penalty,
            duplicate_action_penalty=duplicate_penalty,
            unsupported_claim_penalty=unsupported_penalty,
            scope_leak_penalty=scope_penalty,
            invalid_tool_penalty=invalid_tool_penalty,
            soft_reward=soft_reward,
            reward=self.reject_reward if rejected else soft_reward,
            hard_gate_rejected=rejected,
            fallback=rejected,
            gate_reasons=list(gate.reasons),
            gate=gate,
        )

    score = calculate
    compute = calculate


def calculate_reward(trajectory: Any, *, calculator: Optional[GRPORewardCalculator] = None) -> RewardBreakdown:
    return (calculator or GRPORewardCalculator()).calculate(trajectory)


RewardCalculator = GRPORewardCalculator

__all__ = ["RewardWeights", "RewardBreakdown", "GRPORewardCalculator", "RewardCalculator", "calculate_reward"]
