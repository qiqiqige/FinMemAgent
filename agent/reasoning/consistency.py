from __future__ import annotations

"""Answer Consistency Validator — cross-option contradiction detection.

Detects subtle consistency issues that format-level checks miss:
- Mutually exclusive option pairs (e.g., both "增长" and "下降")
- Evidence-to-answer traceability gaps
- Multi-select completeness verification
"""

from typing import Any


# ============================================================================
# Contradictory keyword pairs for rule-based detection
# ============================================================================

CONTRADICTORY_PAIRS: list[tuple[list[str], list[str]]] = [
    (["增长", "上升", "提高", "增加", "扩大", "增强"],
     ["下降", "减少", "降低", "萎缩", "缩小", "减弱"]),
    (["必须", "应当", "须", "需要"],
     ["无需", "不必", "不用", "不得", "禁止"]),
    (["高于", "超过", "大于", "多于"],
     ["低于", "不足", "小于", "少于"]),
    (["正确", "是", "对"],
     ["错误", "否", "错", "不正确"]),
    (["盈利", "净利润为正", "有利润"],
     ["亏损", "净利润为负", "无利润"]),
    (["可以", "允许", "有权"],
     ["不得", "禁止", "无权"]),
    (["承担", "负责", "负有责任"],
     ["不承担", "免除", "不负责任"]),
    (["合并报表", "合并口径"],
     ["母公司报表", "母公司口径"]),
    (["预测", "预计", "E", "预估"],
     ["实际", "实现", "A"]),
]


def check_consistency_rule_based(
    answer: str,
    judgments: list[dict[str, Any]],
    domain: str = "",
) -> list[str]:
    """Fast rule-based consistency check for multi-select answers.

    Detects obvious contradictions: if option A mentions "增长" and option B
    mentions "下降", both can't be true unless they refer to different things.

    Uses both generic and domain-specific contradiction pairs.

    Returns list of issue descriptions (empty = no issues).
    """
    issues: list[str] = []

    if len(answer) <= 1:
        return issues  # Single-option answers don't have inter-option contradictions

    # Get true judgments
    true_judgments = [
        j for j in judgments
        if j.get("verdict") == "true" and j.get("option", "") in answer
    ]

    if len(true_judgments) <= 1:
        return issues

    # Combine generic and domain-specific contradiction pairs
    from agent.reasoning.domain_playbooks import get_contradiction_pairs
    domain_pairs = get_contradiction_pairs(domain) if domain else []
    all_pairs = list(CONTRADICTORY_PAIRS) + domain_pairs

    # Pairwise check
    for i, ji in enumerate(true_judgments):
        for jj in true_judgments[i + 1:]:
            reason_i = ji.get("reason", "")
            reason_j = jj.get("reason", "")

            for pos_set, neg_set in all_pairs:
                i_pos = any(kw in reason_i for kw in pos_set)
                i_neg = any(kw in reason_i for kw in neg_set)
                j_pos = any(kw in reason_j for kw in pos_set)
                j_neg = any(kw in reason_j for kw in neg_set)

                # Potential contradiction: one says positive, other says negative
                if (i_pos and j_neg) or (i_neg and j_pos):
                    # But they might refer to different entities — flag as warning
                    issues.append(
                        f"潜在矛盾: 选项{ji['option']}({reason_i[:30]})与"
                        f"选项{jj['option']}({reason_j[:30]})可能互斥"
                    )
                    break  # One contradiction pair is enough for this option

    return issues


def lightweight_multi_rerank(
    answer: str,
    judgments: list[dict[str, Any]],
    answer_format: str,
) -> tuple[str, float]:
    """Lightweight multi-select re-ranking without a full verifier call.

    When confidence is low, uses confidence-weighted rules to adjust the
    multi-select answer instead of triggering the expensive verifier.

    Rules:
    1. Remove options with confidence < 0.5 and no evidence
    2. Add options with confidence > 0.7 that were marked true but somehow excluded
    3. Sort by confidence for tie-breaking

    Returns (adjusted_answer, new_confidence).
    """
    if answer_format != "multi":
        return answer, 0.5

    import math

    # Build option confidence map
    opt_conf: dict[str, float] = {}
    opt_verdict: dict[str, str] = {}
    opt_evidence: dict[str, list] = {}
    for j in judgments:
        opt = j.get("option", "")
        opt_conf[opt] = j.get("confidence", 0.5)
        opt_verdict[opt] = j.get("verdict", "unknown")
        opt_evidence[opt] = j.get("evidence_ids", [])

    # Rule 1: Remove low-confidence, no-evidence options from answer
    selected = list(answer)
    filtered = []
    for opt in selected:
        conf = opt_conf.get(opt, 0.5)
        has_evidence = bool(opt_evidence.get(opt, []))
        verdict = opt_verdict.get(opt, "unknown")
        if conf >= 0.45 and (has_evidence or verdict == "true"):
            filtered.append(opt)

    # Rule 2: Add high-confidence true options not in the answer
    for opt, verdict in opt_verdict.items():
        if verdict == "true" and opt_conf.get(opt, 0) > 0.6 and opt not in filtered:
            if opt_evidence.get(opt):
                filtered.append(opt)

    if not filtered:
        # Fallback: keep highest confidence option
        best_opt = max(opt_conf, key=opt_conf.get)
        filtered = [best_opt]

    # Rule 3: Sort and dedup
    new_answer = "".join(sorted(set(filtered)))

    # Compute new confidence (geometric mean of selected)
    scores = [max(opt_conf.get(opt, 0.5), 0.01) for opt in new_answer]
    try:
        new_conf = math.exp(sum(math.log(s) for s in scores) / len(scores))
    except (ValueError, OverflowError):
        new_conf = sum(scores) / len(scores) if scores else 0.5

    return new_answer, new_conf


def check_traceability(
    answer: str,
    judgments: list[dict[str, Any]],
) -> dict[str, str]:
    """Verify that each selected option has evidence support.

    Returns: {option_letter: status}
      - "supported": Has evidence IDs and verdict is true
      - "no_evidence_cited": Verdict is true but no evidence_ids
      - "no_judgment_found": Option in answer but not in judgments
      - "verdict_not_true": Option in answer but verdict is not true
    """
    result: dict[str, str] = {}

    for opt_letter in answer:
        jud = next(
            (j for j in judgments if j.get("option") == opt_letter),
            None
        )

        if not jud:
            result[opt_letter] = "no_judgment_found"
        elif not jud.get("evidence_ids"):
            result[opt_letter] = "no_evidence_cited"
        elif jud.get("verdict") != "true":
            result[opt_letter] = f"verdict_is_{jud.get('verdict', 'unknown')}"
        else:
            result[opt_letter] = "supported"

    return result


def compute_answer_confidence(
    answer: str,
    judgments: list[dict[str, Any]],
    traceability: dict[str, str],
) -> float:
    """Compute aggregate answer confidence with evidence support penalty.

    Uses geometric mean (robust to single-option outliers) × coverage_penalty.
    Instead of hard 0.5× penalty for missing evidence, scales by actual
    evidence coverage ratio per option.
    """
    import math

    if not answer:
        return 0.0

    scores: list[float] = []
    for opt_letter in answer:
        jud = next(
            (j for j in judgments if j.get("option") == opt_letter),
            None
        )
        base = jud.get("confidence", 0.5) if jud else 0.3

        # Evidence coverage penalty: proportional to evidence availability
        status = traceability.get(opt_letter, "")
        if status == "supported":
            evidence_penalty = 1.0
        elif status == "no_evidence_cited":
            evidence_penalty = 0.6   # Judgment exists but no citation — moderate penalty
        elif status == "no_judgment_found":
            evidence_penalty = 0.4   # No judgment at all — heavier penalty
        else:
            evidence_penalty = 0.5   # Verdict mismatch

        scores.append(base * evidence_penalty)

    # Geometric mean: balances all options, robust to single outliers
    clamped = [max(s, 0.01) for s in scores]
    try:
        return math.exp(sum(math.log(s) for s in clamped) / len(clamped))
    except (ValueError, OverflowError):
        return sum(scores) / len(scores) if scores else 0.0


def qwen_consistency_check(
    answer: str,
    question: str,
    options: dict[str, str],
    answer_format: str,
    judgments: list[dict[str, Any]],
    evidence_text: str,
    qwen_client: Any,
) -> dict[str, Any]:
    """Use Qwen for deeper consistency validation.

    This catches subtle contradictions that rule-based checks miss.
    Only call for multi-select answers or when rule-based detects issues.
    """
    import json

    if not qwen_client or not qwen_client.available():
        return {"issues": [], "is_consistent": True}

    messages = [
        {"role": "system", "content": (
            "你是答案一致性检查器。检查多选答案是否存在逻辑矛盾。"
            "例如：同时选择'增长了'和'下降了'、'必须'和'无需'等。"
            "如果选项针对不同实体/时间/条件，则不是矛盾。"
            "输出JSON: {is_consistent: bool, issues: [str], suggestion: str}"
        )},
        {"role": "user", "content": json.dumps({
            "question": question,
            "options": options,
            "answer_format": answer_format,
            "answer": answer,
            "judgments": judgments,
            "evidence": evidence_text[:2000],
        }, ensure_ascii=False)},
    ]

    try:
        data = qwen_client.chat_json_for_stage(
            messages, stage="consistency", difficulty="medium",
        )
        return data
    except Exception:
        return {"issues": [], "is_consistent": True}


# ============================================================================
# Master post-processing pipeline
# ============================================================================

def post_process_answer(
    raw_answer: str,
    raw_judgments: list[dict[str, Any]],
    question: str,
    options: dict[str, str],
    answer_format: str,
    evidence_text: str,
    qwen_client: Any | None = None,
) -> dict[str, Any]:
    """Run the complete answer post-processing pipeline.

    1. Format normalization
    2. Consistency check (rule-based)
    3. Evidence traceability
    4. Confidence scoring
    5. Conditional: Qwen deep consistency check

    Returns:
        {answer, confidence, consistency_issues, traceability, needs_revision}
    """
    from agent.reasoning.answer_normalizer import normalize_answer

    # Layer 1: Format normalization
    answer = normalize_answer(raw_answer, answer_format, fallback="A")

    # Layer 2: Consistency check
    consistency_issues = check_consistency_rule_based(answer, raw_judgments)

    # Layer 3: Evidence traceability
    traceability = check_traceability(answer, raw_judgments)

    # Layer 4: Confidence scoring
    confidence = compute_answer_confidence(answer, raw_judgments, traceability)

    # Layer 5 (conditional): Deep Qwen consistency check
    if consistency_issues and qwen_client and qwen_client.available():
        try:
            result = qwen_consistency_check(
                answer, question, options, answer_format,
                raw_judgments, evidence_text, qwen_client,
            )
            if not result.get("is_consistent", True):
                consistency_issues.extend(result.get("issues", []))
        except Exception:
            pass

    needs_revision = (
        len(consistency_issues) > 0
        or confidence < 0.65
    )

    return {
        "answer": answer,
        "confidence": round(confidence, 4),
        "consistency_issues": consistency_issues,
        "traceability": traceability,
        "needs_revision": needs_revision,
    }
