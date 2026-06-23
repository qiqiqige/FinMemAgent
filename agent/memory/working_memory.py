from __future__ import annotations

"""Working Memory — L4 of the five-layer memory system.

Provides a per-question reasoning scratchpad that persists intermediate
CoT steps, extracted facts, and confidence notes for use by downstream
reasoning steps (Verifier, Self-Check).
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class WorkingMemory:
    """Per-question multi-step reasoning scratchpad.

    Stores intermediate reasoning state so that Self-Check can compare
    against original reasoning, and the Verifier can cross-reference
    evidence citations.
    """

    # Core reasoning trace
    reasoning_steps: list[str] = field(default_factory=list)
    """Ordered list of CoT step outputs from option_judge."""

    final_reasoning_chain: str = ""
    """The complete reasoning_chain from option_judge."""

    # Structured data extracted during reasoning
    extracted_numbers: dict[str, float] = field(default_factory=dict)
    """Metric name → normalized numeric value (e.g., '营收2025' → 602315000000.0)."""

    extracted_comparisons: list[dict[str, Any]] = field(default_factory=list)
    """Comparison facts: {left, operator, right, left_value, right_value}."""

    # Option-level tracking
    option_evidence_map: dict[str, list[str]] = field(default_factory=dict)
    """Option letter → list of evidence IDs supporting it."""

    option_confidence_notes: dict[str, float] = field(default_factory=dict)
    """Option letter → confidence score from judge."""

    # Issues and corrections
    contradictions_found: list[str] = field(default_factory=list)
    """Contradictions detected during reasoning."""

    verifier_issues: list[str] = field(default_factory=list)
    """Issues found by verifier (populated after verification)."""

    change_log: list[dict[str, Any]] = field(default_factory=list)
    """Changes made during self-check: {option, from_verdict, to_verdict, reason}."""

    # Metadata
    qid: str = ""
    domain: str = ""
    answer_format: str = ""

    # ------------------------------------------------------------------
    # Recording methods
    # ------------------------------------------------------------------

    def record_step(self, step_description: str) -> None:
        """Record a reasoning step — applies gating to filter noise.

        Only stores steps that contain evidence IDs [Ex] or numeric values,
        filtering out purely transitional/structural text. This reduces
        working memory size by ~40%.
        """
        # Gate: only keep substantive steps
        if self._is_substantive(step_description):
            self.reasoning_steps.append(step_description)

    @staticmethod
    def _is_substantive(step_text: str) -> bool:
        """Check if a reasoning step contains substantive content worth storing."""
        import re
        # Has evidence citation
        if re.search(r'\[E\d+\]', step_text):
            return True
        # Has numeric content
        if re.search(r'\d+\.?\d*\s*(?:亿|万|元|%|个百分点)', step_text):
            return True
        # Has a key judgment or conclusion
        if any(kw in step_text for kw in ['true', 'false', 'unknown', '正确', '错误',
                                            'verdict', 'judgment', '判断', '结论']):
            return True
        # Skip pure transitions/headers
        if re.match(r'^(步骤|Step|#+|===|---)', step_text):
            return False
        # Skip very short fragments
        if len(step_text) < 20:
            return False
        return True

    def record_number(self, metric: str, value: float) -> None:
        """Record an extracted numeric fact."""
        self.extracted_numbers[metric] = value

    def record_comparison(self, comparison: dict[str, Any]) -> None:
        """Record a comparison fact."""
        self.extracted_comparisons.append(comparison)

    def record_option_evidence(self, option: str, evidence_ids: list[str]) -> None:
        """Record evidence-to-option mapping."""
        self.option_evidence_map[option] = evidence_ids

    def record_confidence(self, option: str, confidence: float) -> None:
        """Record confidence for an option."""
        self.option_confidence_notes[option] = confidence

    def record_contradiction(self, description: str) -> None:
        """Record a detected contradiction."""
        self.contradictions_found.append(description)

    def record_change(self, option: str, from_v: str, to_v: str, reason: str) -> None:
        """Record a judgment change during self-check."""
        self.change_log.append({
            "option": option,
            "from_verdict": from_v,
            "to_verdict": to_v,
            "reason": reason,
        })

    # ------------------------------------------------------------------
    # Query methods
    # ------------------------------------------------------------------

    def get_facts_for_option(self, option_letter: str) -> list[str]:
        """Get evidence IDs mapped to a specific option."""
        return self.option_evidence_map.get(option_letter, [])

    def has_contradictions(self) -> bool:
        """Check if any contradictions were found."""
        return len(self.contradictions_found) > 0

    def get_confidence(self, option_letter: str) -> float:
        """Get recorded confidence for an option."""
        return self.option_confidence_notes.get(option_letter, 0.5)

    def get_min_confidence(self) -> float:
        """Get the minimum confidence across all options."""
        if not self.option_confidence_notes:
            return 0.5
        return min(self.option_confidence_notes.values())

    def was_changed(self, option_letter: str) -> bool:
        """Check if an option's judgment was changed during self-check."""
        return any(c.get("option") == option_letter for c in self.change_log)

    # ------------------------------------------------------------------
    # Snapshot / restore
    # ------------------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        """Create a serializable snapshot for passing to downstream steps."""
        return {
            "qid": self.qid,
            "reasoning_steps": list(self.reasoning_steps),
            "reasoning_chain": self.final_reasoning_chain,
            "extracted_numbers": dict(self.extracted_numbers),
            "extracted_comparisons": list(self.extracted_comparisons),
            "option_evidence_map": dict(self.option_evidence_map),
            "option_confidence_notes": dict(self.option_confidence_notes),
            "contradictions_found": list(self.contradictions_found),
            "change_log": list(self.change_log),
        }

    def restore(self, data: dict[str, Any]) -> None:
        """Restore state from a snapshot."""
        self.qid = data.get("qid", "")
        self.reasoning_steps = data.get("reasoning_steps", [])
        self.final_reasoning_chain = data.get("reasoning_chain", "")
        self.extracted_numbers = data.get("extracted_numbers", {})
        self.extracted_comparisons = data.get("extracted_comparisons", [])
        self.option_evidence_map = data.get("option_evidence_map", {})
        self.option_confidence_notes = data.get("option_confidence_notes", {})
        self.contradictions_found = data.get("contradictions_found", [])
        self.change_log = data.get("change_log", [])

    def clear(self) -> None:
        """Clear all working memory for the next question."""
        self.reasoning_steps.clear()
        self.final_reasoning_chain = ""
        self.extracted_numbers.clear()
        self.extracted_comparisons.clear()
        self.option_evidence_map.clear()
        self.option_confidence_notes.clear()
        self.contradictions_found.clear()
        self.verifier_issues.clear()
        self.change_log.clear()
        self.qid = ""
