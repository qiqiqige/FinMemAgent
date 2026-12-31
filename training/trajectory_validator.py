"""Evidence and eligibility gates for tool-selection trajectories."""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from .tool_trajectory_schema import (
    ACTION_TYPES,
    ELIGIBILITY_VALUES,
    RESULT_STATUSES,
    TRAJECTORY_SOURCES,
    ToolAction,
    TrajectoryRecord,
    TrajectoryValidationResult,
    ValidationIssue,
)


class TrajectoryValidator:
    """Validate actions before they can become SFT or preference examples."""

    def __init__(self, *, require_quality_gate: bool = True, allow_synthetic: bool = True) -> None:
        self.require_quality_gate = bool(require_quality_gate)
        self.allow_synthetic = bool(allow_synthetic)

    def validate_action(self, action: ToolAction) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        step = action.step_id
        if not action.trace_id:
            issues.append(ValidationIssue("missing_trace_id", "trace_id is required", step_id=step))
        if not action.step_id:
            issues.append(ValidationIssue("missing_step_id", "step_id is required", step_id=step))
        if action.action_type not in ACTION_TYPES:
            issues.append(ValidationIssue("invalid_action_type", f"unsupported action_type {action.action_type!r}", step_id=step))
        if action.result_status not in RESULT_STATUSES:
            issues.append(ValidationIssue("invalid_result_status", f"unsupported result_status {action.result_status!r}", step_id=step))
        if action.action_type not in {"stop", "clarify"} and not action.tool_name:
            issues.append(ValidationIssue("missing_tool_name", "tool_name is required for tool actions", step_id=step))
        if action.result_status in {"failed", "timeout"} and not action.failure_code:
            issues.append(ValidationIssue("missing_failure_code", "failed or timed out actions require failure_code", step_id=step))
        if action.token_budget_after > action.token_budget_before and action.token_budget_before > 0:
            issues.append(ValidationIssue("token_budget_increase", "token budget cannot increase within a step", step_id=step))
        if action.action_type in {"search_bm25", "search_vector", "search_structured", "refill_parent", "read_table", "verify_citation"} and action.result_status == "succeeded" and not action.evidence_ids:
            issues.append(ValidationIssue("missing_evidence_ids", "successful evidence action requires evidence_ids", severity="warning", step_id=step))
        if self.require_quality_gate and (action.is_stop or action.action_type == "verify_citation") and not action.evidence_quality_gate:
            issues.append(ValidationIssue("evidence_gate_missing", "stop or citation verification requires evidence_quality_gate", step_id=step))
        if action.is_stop:
            if action.citation_locator_valid_rate is not None and action.citation_locator_valid_rate < 1.0:
                issues.append(ValidationIssue("invalid_stop_locator", "stop action requires valid citation locators", step_id=step))
            if action.citation_support_rate is not None and action.citation_support_rate < 1.0:
                issues.append(ValidationIssue("unsupported_stop_citation", "stop action requires fully supported citations", step_id=step))
            if action.unsupported_claim_rate is not None and action.unsupported_claim_rate > 0.0:
                issues.append(ValidationIssue("unsupported_stop_claim", "stop action cannot contain unsupported claims", step_id=step))
            if action.scope_leak_rate is not None and action.scope_leak_rate > 0.0:
                issues.append(ValidationIssue("scope_leak_at_stop", "stop action cannot contain scope leakage", step_id=step))
        return issues

    def validate(self, trajectory: TrajectoryRecord | Mapping[str, Any]) -> TrajectoryValidationResult:
        record = trajectory if isinstance(trajectory, TrajectoryRecord) else TrajectoryRecord.from_dict(trajectory)
        issues: list[ValidationIssue] = []
        if not record.trajectory_id:
            issues.append(ValidationIssue("missing_trajectory_id", "trajectory_id is required"))
        if not record.question_hash:
            issues.append(ValidationIssue("missing_question_hash", "question_hash is required"))
        if record.source not in TRAJECTORY_SOURCES:
            issues.append(ValidationIssue("invalid_source", f"unsupported source {record.source!r}"))
        if record.source == "synthetic" and not self.allow_synthetic:
            issues.append(ValidationIssue("synthetic_not_allowed", "synthetic trajectories are disabled"))
        if record.eligibility not in ELIGIBILITY_VALUES:
            issues.append(ValidationIssue("invalid_eligibility", f"unsupported eligibility {record.eligibility!r}"))
        if record.is_training_gold and record.source != "human_review":
            issues.append(ValidationIssue("gold_requires_human_review", "is_training_gold requires source=human_review"))
        if record.is_training_gold and record.eligibility != "training_gold":
            issues.append(ValidationIssue("gold_eligibility_mismatch", "gold trajectories require eligibility=training_gold"))
        if record.source in {"weak_label", "official_anchor"}:
            issues.append(ValidationIssue("label_not_training_gold", "weak labels and official anchors are analysis-only", severity="error"))
        if record.is_training_gold and (record.citation_locator_valid_rate is None or record.citation_locator_valid_rate < 1.0):
            issues.append(ValidationIssue("gold_locator_gate_failed", "gold trajectory requires valid citation locators"))
        if record.is_training_gold and (record.citation_support_rate is None or record.citation_support_rate < 1.0):
            issues.append(ValidationIssue("gold_support_gate_failed", "gold trajectory requires citation support rate 1"))
        if record.is_training_gold and (record.unsupported_claim_rate is None or record.unsupported_claim_rate > 0.0):
            issues.append(ValidationIssue("gold_claim_gate_failed", "gold trajectory cannot contain unsupported claims"))
        if record.scope_leak_rate is not None and record.scope_leak_rate > 0.0:
            issues.append(ValidationIssue("scope_leak", "trajectory contains scope leakage"))
        if not record.actions:
            issues.append(ValidationIssue("missing_actions", "trajectory must contain at least one action"))
        for action in record.actions:
            issues.extend(self.validate_action(action))
        return TrajectoryValidationResult(
            valid=not any(issue.severity == "error" for issue in issues),
            eligible=record.eligibility in {"training_candidate", "training_gold"} and not any(issue.severity == "error" for issue in issues),
            is_training_gold=record.is_training_gold and not any(issue.severity == "error" for issue in issues),
            issues=issues,
            normalized=record,
        )


def validate_trajectory(trajectory: TrajectoryRecord | Mapping[str, Any], **kwargs: Any) -> TrajectoryValidationResult:
    return TrajectoryValidator(**kwargs).validate(trajectory)


def validate_actions(actions: Iterable[ToolAction | Mapping[str, Any]], **kwargs: Any) -> list[ValidationIssue]:
    validator = TrajectoryValidator(**kwargs)
    issues: list[ValidationIssue] = []
    for value in actions:
        action = value if isinstance(value, ToolAction) else ToolAction.from_dict(value)
        issues.extend(validator.validate_action(action))
    return issues


__all__ = ["TrajectoryValidator", "validate_trajectory", "validate_actions"]
