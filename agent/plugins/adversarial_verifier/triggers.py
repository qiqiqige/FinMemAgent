"""对抗性验证的风险评分与触发判定。

Risk scoring and trigger decision for adversarial verification.
Calculates a weighted risk score (0.0–1.0) from three dimensions:
- confidence (40%): how certain V14 was about its answer
- question_type (30%): multi-choice is riskier than true/false
- domain (30%): regulatory and financial_reports are hardest
"""

from __future__ import annotations

from dataclasses import dataclass

from agent.schemas import Question


@dataclass(frozen=True)
class RiskAssessment:
    """Result of risk-scoring a V14 answer."""

    qid: str
    confidence: float
    question_type: str              # mcq / multi / tf
    domain: str
    weighted_score: float           # 0.0–1.0, higher = riskier
    triggered: bool                 # True if verification should run
    force_trigger: bool = False     # 强制触发时忽略分数阈值
    force_reason: str = ""


def compute_risk_score(answer_result: dict, question: Question) -> RiskAssessment:
    """Compute risk score for a V14 answer result.

    Args:
        answer_result: dict from answer_results.jsonl with keys
            qid, answer, confidence, evidence, token_usage, raw_response, metadata.
        question: the original Question object.

    Returns:
        RiskAssessment with weighted score and trigger decision.
    """
    confidence = float(answer_result.get("confidence", 0.0))

    # --- 置信度维度 (0.0–1.0，越高表示置信度越低、风险越大) ---
    if confidence < 0.7:
        conf_score = 1.0
    elif confidence < 0.85:
        conf_score = 0.5
    else:
        conf_score = 0.0

    # --- 题型维度 ---
    answer_format = question.answer_format
    if answer_format == "multi":
        type_score = 1.0
    elif answer_format == "mcq":
        type_score = 0.5
    else:  # tf
        type_score = 0.0

    # --- 领域维度 ---
    domain = question.domain
    if domain in ("regulatory", "financial_reports"):
        domain_score = 1.0
    elif domain in ("insurance", "financial_contracts"):
        domain_score = 0.5
    else:  # research
        domain_score = 0.0

    # --- 加权合成 ---
    weighted = 0.40 * conf_score + 0.30 * type_score + 0.30 * domain_score

    # --- 强制触发条件（绕过分数阈值） ---
    force_trigger = False
    force_reasons: list[str] = []
    if answer_format == "multi" and confidence < 0.85:
        force_trigger = True
        force_reasons.append("multi-choice with low confidence")
    question_type_label = question.type or ""
    if "计算" in question_type_label or "财务指标对比" in question_type_label:
        force_trigger = True
        force_reasons.append(f"calculation question: {question_type_label}")
    force_reason = "; ".join(force_reasons)

    triggered = force_trigger or weighted >= 0.5

    return RiskAssessment(
        qid=question.qid,
        confidence=confidence,
        question_type=answer_format,
        domain=domain,
        weighted_score=weighted,
        triggered=triggered,
        force_trigger=force_trigger,
        force_reason=force_reason,
    )


def should_trigger(assessment: RiskAssessment, mode: str = "conservative") -> bool:
    """Return True if verification should run for this question.

    Args:
        assessment: the RiskAssessment to evaluate.
        mode: "conservative" (default, force + score >= 0.5) or
            "aggressive" (score >= 0.3).

    Returns:
        True if this question should be verified.

    Raises:
        ValueError: if mode is not 'conservative' or 'aggressive'.
    """
    if mode not in ("conservative", "aggressive"):
        raise ValueError(f"Invalid mode: {mode!r}. Expected 'conservative' or 'aggressive'.")
    if mode == "aggressive":
        return assessment.weighted_score >= 0.3
    return assessment.triggered  # 保守模式：使用已有触发判定
