"""Deterministic preference shadow evaluator with an evidence-quality fallback."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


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


def _get(value: Any, *names: str, default: Any = None) -> Any:
    item = _as_dict(value)
    for name in names:
        if name in item and item[name] is not None:
            return item[name]
        direct = getattr(value, name, None)
        if direct is not None:
            return direct
    return default


def _metric(candidate: Any, *names: str, default: float = 0.0) -> float:
    nested = _get(candidate, "quality", "metrics", default={}) or {}
    for name in names:
        value = _get(candidate, name, default=None)
        if value is None and isinstance(nested, Mapping):
            value = nested.get(name)
        if value is not None:
            try:
                return max(0.0, float(value))
            except (TypeError, ValueError):
                return default
    return default


@dataclass
class PreferenceShadowConfig:
    max_token_budget: int = 4000
    max_unsupported_claim_rate: float = 0.0
    max_scope_leak_rate: float = 0.0
    min_citation_support_rate: float = 0.0
    require_locator: bool = True
    real_model_call: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ShadowDecision:
    pair_id: str
    policy_version: str
    selected_candidate: str
    reference_candidate: str
    gate_result: bool
    divergence_reason: str = ""
    would_route: bool = False
    would_stop: bool = False
    fallback: bool = False
    chosen_score: float = 0.0
    rejected_score: float = 0.0
    chosen_gate_pass: bool = False
    rejected_gate_pass: bool = False
    token_delta: float = 0.0
    latency_delta_ms: float = 0.0
    unsupported_claim_rate: float = 0.0
    scope_leak_rate: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ShadowPreferencePolicy:
    """Evaluate a pair without calling a model.

    The selected candidate is used only for offline shadow metrics. A failed
    chosen evidence gate always produces a fallback decision.
    """

    def __init__(self, *, policy_version: str = "rule-shadow-v1", config: Optional[PreferenceShadowConfig] = None) -> None:
        self.policy_version = str(policy_version)
        self.config = config or PreferenceShadowConfig()

    def _gate(self, candidate: Any) -> tuple[bool, List[str]]:
        reasons: List[str] = []
        token_count = _metric(candidate, "token_count", "token_cost", default=0.0)
        unsupported = _metric(candidate, "unsupported_claim_rate", default=0.0)
        if unsupported == 0.0 and _metric(candidate, "unsupported_claim_count", "unsupported_claims", default=0.0) > 0.0:
            unsupported = 1.0
        scope_leak = _metric(candidate, "scope_leak_rate", default=0.0)
        citation = _metric(candidate, "citation_support_rate", "citation_support_score", default=0.0)
        locator = _metric(candidate, "citation_locator_valid_rate", default=1.0)
        evidence_ids = _get(candidate, "evidence_ids", default=[]) or []
        if token_count > self.config.max_token_budget:
            reasons.append("token_budget_exceeded")
        if unsupported > self.config.max_unsupported_claim_rate:
            reasons.append("unsupported_claim_gate_failed")
        if scope_leak > self.config.max_scope_leak_rate:
            reasons.append("scope_gate_failed")
        if citation < self.config.min_citation_support_rate:
            reasons.append("citation_support_gate_failed")
        if self.config.require_locator and evidence_ids and locator < 1.0:
            reasons.append("citation_locator_gate_failed")
        action_types = _get(candidate, "action_types", default=[]) or []
        stop_completed = bool(_get(candidate, "stop_completed", default=False))
        if not stop_completed and action_types and "stop" not in [str(item).lower() for item in action_types]:
            reasons.append("stop_missing")
        if self.config.require_locator and not evidence_ids and (not action_types or "stop" in [str(item).lower() for item in action_types]):
            reasons.append("missing_evidence")
        if bool(_get(candidate, "safety_bypass", default=False)):
            reasons.append("safety_bypass")
        return not reasons, reasons

    def _score(self, candidate: Any, gate_pass: bool) -> float:
        if not gate_pass:
            return -1_000_000.0
        citation = _metric(candidate, "citation_support_rate", "citation_support_score", default=0.0)
        fact = _metric(candidate, "fact_coverage", "fact_coverage_rate", default=0.0)
        docs = _metric(candidate, "document_coverage", "document_coverage_rate", default=0.0)
        unsupported = _metric(candidate, "unsupported_claim_rate", default=0.0)
        scope_leak = _metric(candidate, "scope_leak_rate", default=0.0)
        token = _metric(candidate, "token_count", "token_cost", default=0.0)
        latency = _metric(candidate, "latency_ms", default=0.0)
        return 2.0 * citation + fact + 0.5 * docs - 4.0 * unsupported - 5.0 * scope_leak - token / 10000.0 - latency / 10000.0

    def evaluate_pair(self, pair: Any) -> ShadowDecision:
        pair_id = str(_get(pair, "pair_id", "id", default=""))
        chosen = _get(pair, "chosen", "chosen_candidate", default={})
        rejected = _get(pair, "rejected", "rejected_candidate", default={})
        chosen_pass, chosen_reasons = self._gate(chosen)
        rejected_pass, rejected_reasons = self._gate(rejected)
        chosen_score = self._score(chosen, chosen_pass)
        rejected_score = self._score(rejected, rejected_pass)
        if not chosen_pass:
            return ShadowDecision(
                pair_id=pair_id,
                policy_version=self.policy_version,
                selected_candidate="fallback_rule",
                reference_candidate="chosen",
                gate_result=False,
                divergence_reason="chosen_gate_failed:" + ",".join(chosen_reasons),
                would_route=False,
                would_stop=False,
                fallback=True,
                chosen_score=chosen_score,
                rejected_score=rejected_score,
                chosen_gate_pass=False,
                rejected_gate_pass=rejected_pass,
                token_delta=_metric(chosen, "token_count", "token_cost") - _metric(rejected, "token_count", "token_cost"),
                latency_delta_ms=_metric(chosen, "latency_ms") - _metric(rejected, "latency_ms"),
                unsupported_claim_rate=max(_metric(chosen, "unsupported_claim_rate"), _metric(rejected, "unsupported_claim_rate")),
                scope_leak_rate=max(_metric(chosen, "scope_leak_rate"), _metric(rejected, "scope_leak_rate")),
            )
        selected = "chosen" if chosen_score >= rejected_score or not rejected_pass else "rejected"
        divergence = "" if selected == "chosen" else "shadow_selected_rejected"
        return ShadowDecision(
            pair_id=pair_id,
            policy_version=self.policy_version,
            selected_candidate=selected,
            reference_candidate="chosen",
            gate_result=True,
            divergence_reason=divergence,
            would_route=True,
            would_stop=True,
            fallback=False,
            chosen_score=chosen_score,
            rejected_score=rejected_score,
            chosen_gate_pass=chosen_pass,
            rejected_gate_pass=rejected_pass,
            token_delta=_metric(chosen, "token_count", "token_cost") - _metric(rejected, "token_count", "token_cost"),
            latency_delta_ms=_metric(chosen, "latency_ms") - _metric(rejected, "latency_ms"),
            unsupported_claim_rate=max(_metric(chosen, "unsupported_claim_rate"), _metric(rejected, "unsupported_claim_rate")),
            scope_leak_rate=max(_metric(chosen, "scope_leak_rate"), _metric(rejected, "scope_leak_rate")),
        )

    def evaluate(self, pairs: Iterable[Any]) -> Dict[str, Any]:
        decisions = [self.evaluate_pair(pair) for pair in pairs]
        pair_count = len(decisions)
        eligible = [item for item in decisions if item.gate_result]
        selected_chosen = sum(item.selected_candidate == "chosen" for item in eligible)
        return {
            "policy_version": self.policy_version,
            "pair_count": pair_count,
            "eligible_pair_count": len(eligible),
            "shadow_preference_accuracy": selected_chosen / max(1, len(eligible)),
            "evidence_gate_pass_rate": len(eligible) / max(1, pair_count),
            "chosen_gate_pass_rate": sum(item.chosen_gate_pass for item in decisions) / max(1, pair_count),
            "unsupported_claim_rate": sum(item.unsupported_claim_rate for item in decisions) / max(1, pair_count),
            "scope_leak_rate": sum(item.scope_leak_rate for item in decisions) / max(1, pair_count),
            "token_delta": sum(item.token_delta for item in decisions) / max(1, pair_count),
            "latency_delta_ms": sum(item.latency_delta_ms for item in decisions) / max(1, pair_count),
            "fallback_count": sum(item.fallback for item in decisions),
            "real_model_call": bool(self.config.real_model_call),
            "decisions": [item.to_dict() for item in decisions],
        }

    __call__ = evaluate


def evaluate_preference_shadow(pairs: Iterable[Any], *, policy_version: str = "rule-shadow-v1", config: Optional[PreferenceShadowConfig] = None) -> Dict[str, Any]:
    return ShadowPreferencePolicy(policy_version=policy_version, config=config).evaluate(pairs)


__all__ = ["PreferenceShadowConfig", "ShadowDecision", "ShadowPreferencePolicy", "evaluate_preference_shadow"]
