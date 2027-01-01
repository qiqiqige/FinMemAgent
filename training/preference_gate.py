"""Evidence and provenance gates for DPO/KTO preference pairs."""
from __future__ import annotations

from typing import Any, Mapping

from .preference_contracts import PreferenceCandidate, PreferenceGateResult, PreferencePair


class PreferenceGate:
    """Apply hard evidence gates before a pair enters a preference dataset."""

    _blocked_sources = {"weak_label", "official_anchor", "deepseek_review"}
    _allowed_eligibility = {"training_candidate", "training_gold", "eligible", "training"}

    def __init__(self, *, require_human_gold: bool = True, require_snapshot: bool = True) -> None:
        self.require_human_gold = bool(require_human_gold)
        self.require_snapshot = bool(require_snapshot)

    @staticmethod
    def _issue(code: str, message: str) -> dict[str, str]:
        return {"code": code, "message": message}

    def _candidate_issues(self, candidate: PreferenceCandidate, *, chosen: bool) -> list[dict[str, str]]:
        issues: list[dict[str, str]] = []
        prefix = "chosen" if chosen else "rejected"
        if not candidate.candidate_id:
            issues.append(self._issue(f"{prefix}_candidate_id_missing", "candidate_id is required"))
        if not candidate.action_sequence:
            issues.append(self._issue(f"{prefix}_actions_missing", "candidate must contain action_sequence"))
        if candidate.has_scope_leak:
            issues.append(self._issue(f"{prefix}_scope_leak", "candidate contains scope leakage"))
        if candidate.invalid_locator_count > 0:
            issues.append(self._issue(f"{prefix}_invalid_locator", "candidate contains invalid citation locators"))
        if candidate.safety_bypass:
            issues.append(self._issue(f"{prefix}_safety_bypass", "candidate contains an unexplained safety bypass"))
        if chosen:
            if not candidate.evidence_ids:
                issues.append(self._issue("chosen_evidence_missing", "chosen candidate requires evidence_ids"))
            if candidate.citation_locator_valid_rate is None or candidate.citation_locator_valid_rate < 1.0:
                issues.append(self._issue("chosen_locator_gate_failed", "chosen candidate requires valid citation locators"))
            if candidate.citation_support_score is None or candidate.citation_support_score < 1.0:
                issues.append(self._issue("chosen_support_gate_failed", "chosen candidate requires full citation support"))
            if candidate.has_unsupported_claims:
                issues.append(self._issue("chosen_unsupported_claim", "chosen candidate contains unsupported claims"))
            if candidate.token_budget > 0 and candidate.token_count > candidate.token_budget:
                issues.append(self._issue("chosen_token_budget_exceeded", "chosen candidate exceeds token budget"))
            if not candidate.stop_completed and "stop" not in candidate.action_types:
                issues.append(self._issue("chosen_stop_missing", "chosen candidate must include a completed stop action"))
        return issues

    def evaluate(self, pair: PreferencePair | Mapping[str, Any]) -> PreferenceGateResult:
        if not isinstance(pair, PreferencePair):
            pair = PreferencePair.from_dict(pair)
        issues: list[dict[str, str]] = []
        if not pair.pair_id:
            issues.append(self._issue("pair_id_missing", "pair_id is required"))
        if not pair.prompt_hash:
            issues.append(self._issue("prompt_hash_missing", "prompt_hash is required"))
        if not pair.aligned:
            issues.append(self._issue("pair_not_aligned", "chosen and rejected must share prompt, snapshot and scope"))
        if pair.source in self._blocked_sources:
            issues.append(self._issue("label_not_training_gold", "weak labels and official anchors are analysis-only"))
        if pair.eligibility not in self._allowed_eligibility:
            issues.append(self._issue("pair_ineligible", "pair eligibility is not training-eligible"))
        if self.require_human_gold and pair.is_training_gold and pair.source != "human_review":
            issues.append(self._issue("gold_requires_human_review", "training gold requires source=human_review"))
        if self.require_human_gold and not pair.is_training_gold:
            issues.append(self._issue("pair_not_training_gold", "preference training requires a reviewed gold pair"))
        if self.require_snapshot:
            snapshots = {snapshot for snapshot in (pair.retrieval_snapshot_id, pair.chosen.retrieval_snapshot_id, pair.rejected.retrieval_snapshot_id) if snapshot}
            if len(snapshots) != 1:
                issues.append(self._issue("retrieval_snapshot_missing", "pair requires one shared retrieval snapshot"))
        chosen_issues = self._candidate_issues(pair.chosen, chosen=True)
        rejected_issues = self._candidate_issues(pair.rejected, chosen=False)
        issues.extend(chosen_issues)
        issues.extend(rejected_issues)
        chosen_pass = not chosen_issues
        rejected_pass = not rejected_issues
        hard_pair_codes = {"pair_id_missing", "prompt_hash_missing", "pair_not_aligned", "label_not_training_gold", "pair_ineligible", "gold_requires_human_review", "pair_not_training_gold", "retrieval_snapshot_missing"}
        eligible = chosen_pass and rejected_pass and not any(issue["code"] in hard_pair_codes for issue in issues)
        return PreferenceGateResult(
            eligible=eligible,
            chosen_pass=chosen_pass,
            rejected_diagnostic_pass=rejected_pass,
            issues=issues,
        )


def evaluate_preference_pair(pair: PreferencePair | Mapping[str, Any], **kwargs: Any) -> PreferenceGateResult:
    return PreferenceGate(**kwargs).evaluate(pair)


__all__ = ["PreferenceGate", "evaluate_preference_pair"]
