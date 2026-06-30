from __future__ import annotations

"""Answer Normalizer V2 — 4-layer post-processing pipeline.

Layer 1: Format normalization (letter extraction, sort, dedup)
Layer 2: Consistency validation (contradiction detection)
Layer 3: Evidence traceability (citation verification)
Layer 4: Confidence scoring (aggregation with penalties)
"""

import re
from typing import Any

_VALID_LETTERS = set("ABCD")
_TF_LETTERS = set("AB")


# ============================================================================
# Layer 1: Format Normalization
# ============================================================================

def normalize_answer(
    raw: str,
    answer_format: str,
    fallback: str = "A",
) -> str:
    """Normalize an answer string to competition format.

    - mcq: single capital letter A-D
    - tf: single capital letter A or B
    - multi: sorted capital letters, no separators (e.g., "ABC")
    """
    if not raw or not raw.strip():
        return fallback

    # Extract only capital letters A-D
    letters = re.findall(r"[A-D]", raw.upper())

    if not letters:
        return fallback

    if answer_format == "multi":
        # Sort and deduplicate
        result = "".join(sorted(set(letters)))
        return result if result else fallback
    elif answer_format == "tf":
        # Take first valid A/B
        for ch in letters:
            if ch in _TF_LETTERS:
                return ch
        return letters[0] if letters else fallback
    else:
        # mcq: take first valid letter
        for ch in letters:
            if ch in _VALID_LETTERS:
                return ch
        return letters[0] if letters else fallback


def validate_answer(answer: str, answer_format: str) -> bool:
    """Check if an answer string is valid for the given format."""
    if not answer:
        return False
    if answer_format == "tf":
        return bool(re.fullmatch(r"[AB]", answer))
    elif answer_format == "mcq":
        return bool(re.fullmatch(r"[A-D]", answer))
    elif answer_format == "multi":
        if not re.fullmatch(r"[A-D]+", answer):
            return False
        return answer == "".join(sorted(set(answer)))
    return False


def force_correct_answer(raw: str, answer_format: str) -> str:
    """Aggressively correct an invalid answer."""
    letters = re.findall(r"[A-D]", raw.upper())
    if not letters:
        return "A"
    if answer_format == "multi":
        return "".join(sorted(set(letters)))
    if answer_format == "tf":
        for ch in letters:
            if ch in "AB":
                return ch
    return letters[0]


# ============================================================================
# Answer Post-Processor (integrates all 4 layers)
# ============================================================================

class AnswerPostProcessor:
    """4-layer answer post-processing pipeline.

    Usage:
        processor = AnswerPostProcessor()
        result = processor.process(raw_result, question, evidence, qwen)
    """

    def __init__(self, min_confidence: float = 0.65):
        self.min_confidence = min_confidence

    def process(
        self,
        raw_result: dict[str, Any],
        question: str = "",
        options: dict[str, str] | None = None,
        answer_format: str = "mcq",
        evidence_text: str = "",
        qwen_client: Any = None,
    ) -> dict[str, Any]:
        """Run all 4 layers of post-processing.

        Args:
            raw_result: Dict from option_judge_batch with answer, judgments, etc.
            question: The question text.
            options: Options dict.
            answer_format: 'mcq', 'multi', or 'tf'.
            evidence_text: The evidence text (for traceability).
            qwen_client: Optional Qwen client for deep consistency check.

        Returns:
            {answer, confidence, issues, traceability, needs_revision}
        """
        raw_answer = raw_result.get("answer", "")
        judgments = raw_result.get("judgments", [])

        # Layer 1: Format normalization
        answer = normalize_answer(raw_answer, answer_format)

        # Layer 2: Consistency check
        issues = self._check_consistency(answer, judgments, answer_format)

        # Layer 3: Evidence traceability
        traceability = self._check_traceability(answer, judgments)

        # Layer 4: Confidence scoring
        confidence = self._compute_confidence(answer, judgments, traceability)

        # Determine if revision is needed
        needs_revision = (
            len(issues) > 0
            or confidence < self.min_confidence
            or any(v != "supported" for v in traceability.values())
        )

        return {
            "answer": answer,
            "confidence": round(confidence, 4),
            "consistency_issues": issues,
            "traceability": traceability,
            "needs_revision": needs_revision,
        }

    def _check_consistency(
        self,
        answer: str,
        judgments: list[dict[str, Any]],
        answer_format: str,
    ) -> list[str]:
        """Check for inter-option contradictions."""
        issues: list[str] = []

        if answer_format != "multi" or len(answer) <= 1:
            return issues

        from agent.reasoning.consistency import check_consistency_rule_based
        return check_consistency_rule_based(answer, judgments)

    @staticmethod
    def _check_traceability(
        answer: str,
        judgments: list[dict[str, Any]],
    ) -> dict[str, str]:
        """Verify each selected option has evidence support."""
        from agent.reasoning.consistency import check_traceability
        return check_traceability(answer, judgments)

    @staticmethod
    def _compute_confidence(
        answer: str,
        judgments: list[dict[str, Any]],
        traceability: dict[str, str],
    ) -> float:
        """Aggregate confidence with evidence support penalty."""
        from agent.reasoning.consistency import compute_answer_confidence
        return compute_answer_confidence(answer, judgments, traceability)
