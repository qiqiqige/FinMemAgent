"""Rule-based shadow evaluation for tool-selection policies.

No model is called here. The evaluator checks proposed actions against the same
hard evidence gates used by the runtime and returns metrics suitable for a
shadow-mode report.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


DEFAULT_ACTIONS = ("search_bm25", "search_vector", "search_structured", "expand_doc", "refill_parent", "read_table", "calculate", "verify_citation", "clarify", "stop")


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
    return {name: getattr(value, name) for name in dir(value) if not name.startswith("_") and not callable(getattr(value, name))}


def _valid_citation(item: Mapping[str, Any]) -> bool:
    citation = item.get("citation") or {}
    evidence_id = str(item.get("evidence_id") or citation.get("evidence_id") or "")
    return bool(evidence_id) and citation.get("locator") == evidence_id and citation.get("page") is not None


@dataclass
class ToolPolicyConfig:
    allowed_actions: Sequence[str] = DEFAULT_ACTIONS
    max_token_budget: int = 4000
    require_citation_for_stop: bool = True
    require_zero_unsupported_claims_for_stop: bool = True
    require_zero_scope_leak_for_stop: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allowed_actions": list(self.allowed_actions),
            "max_token_budget": self.max_token_budget,
            "require_citation_for_stop": self.require_citation_for_stop,
            "require_zero_unsupported_claims_for_stop": self.require_zero_unsupported_claims_for_stop,
            "require_zero_scope_leak_for_stop": self.require_zero_scope_leak_for_stop,
        }


@dataclass
class ActionEvaluation:
    valid: bool
    action_type: str
    reasons: List[str] = field(default_factory=list)
    stop_correct: Optional[bool] = None
    citation_gate_pass: bool = True
    token_gate_pass: bool = True
    scope_gate_pass: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "action_type": self.action_type,
            "reasons": list(self.reasons),
            "stop_correct": self.stop_correct,
            "citation_gate_pass": self.citation_gate_pass,
            "token_gate_pass": self.token_gate_pass,
            "scope_gate_pass": self.scope_gate_pass,
        }


class ShadowPolicyEvaluator:
    def __init__(self, config: Optional[ToolPolicyConfig] = None) -> None:
        self.config = config or ToolPolicyConfig()

    def evaluate_action(self, action: Any, *, record: Optional[Any] = None) -> ActionEvaluation:
        item = _as_dict(action)
        context = _as_dict(record) if record is not None else {}
        action_type = str(item.get("action_type") or item.get("tool_name") or "").strip()
        reasons: List[str] = []
        valid = action_type in set(self.config.allowed_actions)
        if not valid:
            reasons.append("invalid_action_type")
        token_after = item.get("token_budget_after", context.get("token_budget_after"))
        token_pass = token_after is None or int(token_after) <= self.config.max_token_budget
        if not token_pass:
            valid = False
            reasons.append("token_budget_exceeded")
        citation_pass = True
        scope_pass = True
        if action_type == "stop":
            evidence = item.get("evidence") or context.get("evidence") or []
            citation_pass = (not self.config.require_citation_for_stop) or (bool(evidence) and all(_valid_citation(_as_dict(row)) for row in evidence))
            unsupported = float(item.get("unsupported_claim_rate", context.get("unsupported_claim_rate", 0.0)) or 0.0)
            scope_leak = float(item.get("scope_leak_rate", context.get("scope_leak_rate", 0.0)) or 0.0)
            if self.config.require_citation_for_stop and not citation_pass:
                valid = False
                reasons.append("citation_gate_failed")
            if self.config.require_zero_unsupported_claims_for_stop and unsupported > 0.0:
                valid = False
                reasons.append("unsupported_claim_gate_failed")
            if self.config.require_zero_scope_leak_for_stop and scope_leak > 0.0:
                valid = False
                scope_pass = False
                reasons.append("scope_gate_failed")
            stop_correct = bool(citation_pass and unsupported == 0.0 and scope_leak == 0.0 and not item.get("failure_code"))
        else:
            stop_correct = None
            if item.get("result_status") in {"failed", "timeout"} and action_type not in {"clarify", "stop"}:
                reasons.append("tool_result_failed")
        return ActionEvaluation(valid, action_type, reasons, stop_correct, citation_pass, token_pass, scope_pass)

    def evaluate_trajectory(self, trajectory: Any) -> Dict[str, Any]:
        record = _as_dict(trajectory)
        actions = record.get("actions") or record.get("tool_actions") or record.get("steps") or []
        evaluations = [self.evaluate_action(action, record=record) for action in actions]
        return {
            "trajectory_id": record.get("trajectory_id", record.get("trace_id", "")),
            "action_count": len(evaluations),
            "valid_action_rate": sum(item.valid for item in evaluations) / max(1, len(evaluations)),
            "stop_correctness": sum(item.stop_correct for item in evaluations if item.stop_correct is not None) / max(1, sum(item.stop_correct is not None for item in evaluations)),
            "citation_gate_pass_rate": sum(item.citation_gate_pass for item in evaluations) / max(1, len(evaluations)),
            "token_gate_pass_rate": sum(item.token_gate_pass for item in evaluations) / max(1, len(evaluations)),
            "scope_gate_pass_rate": sum(item.scope_gate_pass for item in evaluations) / max(1, len(evaluations)),
            "evaluations": [item.to_dict() for item in evaluations],
        }

    def evaluate(self, trajectories: Iterable[Any]) -> Dict[str, Any]:
        reports = [self.evaluate_trajectory(item) for item in trajectories]
        actions = sum(int(report["action_count"]) for report in reports)
        return {
            "trajectory_count": len(reports),
            "action_count": actions,
            "valid_action_rate": sum(report["valid_action_rate"] * report["action_count"] for report in reports) / max(1, actions),
            "stop_correctness": sum(report["stop_correctness"] for report in reports) / max(1, len(reports)),
            "citation_gate_pass_rate": sum(report["citation_gate_pass_rate"] for report in reports) / max(1, len(reports)),
            "token_gate_pass_rate": sum(report["token_gate_pass_rate"] for report in reports) / max(1, len(reports)),
            "scope_gate_pass_rate": sum(report["scope_gate_pass_rate"] for report in reports) / max(1, len(reports)),
            "trajectories": reports,
        }


def build_lora_dry_run_config(*, base_model: str, output_dir: str, max_steps: int = 1, learning_rate: float = 1e-4, target: str = "tool_selection_and_stop_policy") -> Dict[str, Any]:
    return {
        "mode": "dry-run",
        "base_model": base_model,
        "output_dir": output_dir,
        "max_steps": int(max_steps),
        "learning_rate": float(learning_rate),
        "target": target,
        "adapter": "peft_lora",
        "evidence_quality_gate": True,
        "real_model_call": False,
    }


def evaluate_shadow_policy(trajectories: Iterable[Any], config: Optional[ToolPolicyConfig] = None) -> Dict[str, Any]:
    return ShadowPolicyEvaluator(config).evaluate(trajectories)


__all__ = ["ToolPolicyConfig", "ActionEvaluation", "ShadowPolicyEvaluator", "build_lora_dry_run_config", "evaluate_shadow_policy"]
