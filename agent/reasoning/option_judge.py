from __future__ import annotations

"""Option Judge — Facade module delegating to qwen_reasoner.py.

This module now acts as a backward-compatible wrapper around the new
domain-specialized reasoner (qwen_reasoner.py). Existing imports of
option_judge_batch and option_judge_all continue to work.

For new code, prefer using qwen_reasoner.reason_with_qwen() directly.
"""

from typing import Any

from agent.schemas import QuestionRecord


def option_judge_batch(
    q: QuestionRecord,
    evidence_text: str,
    qwen_client: Any,
    domain_appendix: str = "",
    difficulty: str = "medium",
) -> dict[str, Any]:
    """Judge all options in a single Qwen call.

    Now delegates to qwen_reasoner.reason_with_qwen().

    Args:
        q: Question record.
        evidence_text: Structured evidence text.
        qwen_client: QwenClient instance.
        domain_appendix: (ignored — now embedded in domain prompts).
        difficulty: Question difficulty.

    Returns:
        Result dict with answer, judgments, reasoning, confidence, tokens.
    """
    from agent.reasoning.qwen_reasoner import reason_with_qwen

    return reason_with_qwen(
        q=q,
        evidence_text=evidence_text,
        qwen_client=qwen_client,
        difficulty=difficulty,
        use_self_consistency=(difficulty == "hard"),
    )


def option_judge_all(
    q: QuestionRecord,
    evidence_text: str,
    qwen_client: Any,
    domain_appendix: str = "",
) -> dict[str, Any]:
    """Judge all options (backward-compatible wrapper).

    Delegates to option_judge_batch with medium difficulty.
    """
    return option_judge_batch(
        q=q,
        evidence_text=evidence_text,
        qwen_client=qwen_client,
        domain_appendix=domain_appendix,
        difficulty="medium",
    )


def option_judge_single(
    q: QuestionRecord,
    option_letter: str,
    evidence_text: str,
    qwen_client: Any,
    domain_appendix: str = "",
) -> dict[str, Any]:
    """Judge a single option (backward-compatible wrapper).

    Delegates to full question reasoning, then extracts the single option.
    """
    result = option_judge_batch(
        q=q,
        evidence_text=evidence_text,
        qwen_client=qwen_client,
        domain_appendix=domain_appendix,
    )
    for j in result.get("judgments", []):
        if j.get("option") == option_letter:
            return j
    return {
        "option": option_letter,
        "verdict": "unknown",
        "confidence": 0.3,
        "evidence_ids": [],
        "calculation": "",
        "reason": "未找到该选项判断",
    }


def option_judge_with_consistency(
    q: QuestionRecord,
    evidence_text: str,
    qwen_client: Any,
    domain_appendix: str = "",
    difficulty: str = "hard",
    num_paths: int = 2,
    temperature_high: float = 0.3,
) -> dict[str, Any]:
    """Self-consistency judging (backward-compatible wrapper).

    Now handled natively by qwen_reasoner with use_self_consistency=True.
    """
    from agent.reasoning.qwen_reasoner import reason_with_qwen

    return reason_with_qwen(
        q=q,
        evidence_text=evidence_text,
        qwen_client=qwen_client,
        difficulty=difficulty,
        use_self_consistency=True,
    )


# Backward-compatible exports
def _determine_answer(judgments: list[dict[str, Any]], answer_format: str) -> str:
    """Derive answer from judgments (backward compat)."""
    from agent.reasoning.qwen_reasoner import _resolve_answer
    return _resolve_answer("", judgments, answer_format)


def _geometric_mean(values: list[float]) -> float:
    """Geometric mean of confidence values."""
    import math
    if not values:
        return 0.5
    clamped = [max(v, 0.01) for v in values]
    try:
        return math.exp(sum(math.log(v) for v in clamped) / len(clamped))
    except (ValueError, OverflowError):
        return sum(values) / len(values)
