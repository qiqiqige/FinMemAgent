"""Hard evidence-quality gates for offline GRPO trajectories."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Mapping, Optional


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


def _rate(value: Any, default: float = 0.0) -> float:
    return max(0.0, min(1.0, _number(value, default)))


def _actions(trajectory: Any) -> List[Dict[str, Any]]:
    raw = _get(trajectory, "actions", "action_sequence", "steps", default=[]) or []
    return [_as_dict(item) for item in raw]


def _action_type(action: Mapping[str, Any]) -> str:
    return str(action.get("action_type") or action.get("tool_name") or "").strip().lower()


@dataclass
class EvidenceGateConfig:
    max_token_budget: int = 4000
    min_citation_locator_valid_rate: float = 1.0
    min_citation_support_rate: float = 1.0
    require_evidence: bool = True
    require_stop_action: bool = True
    allow_correct_clarification_without_evidence: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class EvidenceGateResult:
    passed: bool
    reasons: List[str] = field(default_factory=list)
    trace_id: str = ""
    prompt_hash: str = ""
    evidence_ids: List[str] = field(default_factory=list)
    token_count: int = 0
    token_budget: int = 0
    citation_locator_valid_rate: float = 0.0
    citation_support_rate: float = 0.0
    unsupported_claim_rate: float = 0.0
    scope_leak_rate: float = 0.0
    fallback: bool = False

    @property
    def hard_gate_rejected(self) -> bool:
        return not self.passed

    @property
    def gate_pass(self) -> bool:
        return self.passed

    @property
    def eligible(self) -> bool:
        return self.passed

    @property
    def reason_codes(self) -> List[str]:
        return list(self.reasons)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["hard_gate_rejected"] = self.hard_gate_rejected
        payload["gate_pass"] = self.gate_pass
        return payload


class EvidenceRewardGate:
    """Apply evidence gates without calling a model or modifying a trajectory."""

    def __init__(self, config: Optional[EvidenceGateConfig] = None) -> None:
        self.config = config or EvidenceGateConfig()

    def evaluate(self, trajectory: Any) -> EvidenceGateResult:
        actions = _actions(trajectory)
        evidence_ids = list(_get(trajectory, "evidence_ids", "evidence", default=[]) or [])
        normalized_ids: List[str] = []
        for item in evidence_ids:
            if isinstance(item, Mapping):
                item = item.get("evidence_id") or item.get("id") or ""
            item = str(item).strip()
            if item and item not in normalized_ids:
                normalized_ids.append(item)
        if not normalized_ids:
            for action in actions:
                for item in action.get("evidence_ids", []) or []:
                    item = str(item).strip()
                    if item and item not in normalized_ids:
                        normalized_ids.append(item)

        token_count = int(max(0, _number(_get(trajectory, "token_count", "token_cost", "tokens", default=0))))
        configured_budget = int(max(0, _number(_get(trajectory, "token_budget", default=0))))
        token_budget = configured_budget or self.config.max_token_budget
        locator = _get(trajectory, "citation_locator_valid_rate", "locator_valid_rate", default=None)
        support = _get(trajectory, "citation_support_rate", "citation_support_score", "support_score", default=None)
        if locator is None:
            locator = 1.0 if normalized_ids and not _get(trajectory, "invalid_locator_count", default=0) else 0.0
        if support is None:
            support = 1.0 if normalized_ids else 0.0
        locator_rate = _rate(locator)
        support_rate = _rate(support)
        unsupported_count = int(max(0, _number(_get(trajectory, "unsupported_claim_count", "unsupported_claims", default=0))))
        unsupported_rate = _rate(_get(trajectory, "unsupported_claim_rate", default=None), 1.0 if unsupported_count else 0.0)
        scope_leak = _rate(_get(trajectory, "scope_leak_rate", default=0.0))
        clarification = bool(_get(trajectory, "clarification_correct", "is_correct_clarification", default=False))
        action_types = [_action_type(action) for action in actions]
        stop_present = bool(_get(trajectory, "stop_completed", default=False)) or "stop" in action_types
        stop_verified = bool(_get(trajectory, "stop_verified", "evidence_quality_gate", default=False))
        stop_verified = stop_verified or any(_action_type(action) == "verify_citation" for action in actions)
        stop_verified = stop_verified or any(
            _action_type(action) == "stop" and bool(action.get("evidence_quality_gate") or action.get("stop_verified"))
            for action in actions
        )
        reasons: List[str] = []
        if self.config.require_evidence and not normalized_ids and not (clarification and self.config.allow_correct_clarification_without_evidence):
            reasons.append("evidence_missing")
        if locator_rate < self.config.min_citation_locator_valid_rate and not (clarification and self.config.allow_correct_clarification_without_evidence):
            reasons.append("citation_locator_invalid")
        if support_rate < self.config.min_citation_support_rate and not (clarification and self.config.allow_correct_clarification_without_evidence):
            reasons.append("citation_support_insufficient")
        if unsupported_count > 0 or unsupported_rate > 0.0:
            reasons.append("unsupported_claim")
        if scope_leak > 0.0:
            reasons.append("scope_leak")
        if token_count > token_budget:
            reasons.append("token_budget_exceeded")
        if self.config.require_stop_action and not stop_present and not (
            clarification and self.config.allow_correct_clarification_without_evidence
        ):
            reasons.append("stop_missing")
        if stop_present and not stop_verified and not clarification:
            reasons.append("stop_unverified")
        invalid_locator_count = int(max(0, _number(_get(trajectory, "invalid_locator_count", default=0))))
        if invalid_locator_count > 0 and "citation_locator_invalid" not in reasons:
            reasons.append("citation_locator_invalid")
        return EvidenceGateResult(
            passed=not reasons,
            reasons=reasons,
            trace_id=str(_get(trajectory, "trace_id", "trajectory_id", default="") or ""),
            prompt_hash=str(_get(trajectory, "prompt_hash", "question_hash", default="") or ""),
            evidence_ids=normalized_ids,
            token_count=token_count,
            token_budget=token_budget,
            citation_locator_valid_rate=locator_rate,
            citation_support_rate=support_rate,
            unsupported_claim_rate=unsupported_rate,
            scope_leak_rate=scope_leak,
            fallback=bool(reasons),
        )

    check = evaluate


__all__ = ["EvidenceGateConfig", "EvidenceGateResult", "EvidenceRewardGate"]
