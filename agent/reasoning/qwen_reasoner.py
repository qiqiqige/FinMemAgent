from __future__ import annotations

"""Domain-specialized Qwen reasoner — single-call CoT inference engine.

Replaces the multi-module reasoning pipeline (option_judge + verifier +
self_check + consistency + answer_normalizer) with a clean single-call
architecture:

1. Build domain-specialized prompt with structured evidence
2. Single Qwen API call (qwen3.6-plus for reasoning)
3. Parse structured JSON output
4. Normalize and validate answer
5. Optional self-consistency for hard questions

Key improvements:
- One Qwen call instead of 3-5 (massive token savings)
- Domain-specific system prompts with trap warnings
- Structured output format for reliable parsing
- Rule-based post-validation without extra API calls
"""

import json
import logging
import re
from typing import Any

from agent.schemas import QuestionRecord

logger = logging.getLogger("qwen_reasoner")


def _normalize_verdict(verdict: Any) -> str:
    """Normalize verdict to lowercase 'true', 'false', or 'unknown'.

    Handles: JSON boolean true/false, Chinese (正确/错误/未知),
    Python-style True/False, all-caps TRUE/FALSE, mixed case.
    """
    if verdict is None:
        return "unknown"
    if isinstance(verdict, bool):
        return "true" if verdict else "false"
    if not isinstance(verdict, str):
        return "unknown"
    v = verdict.strip().lower()
    if v in ("true", "yes", "正确", "是", "对", "t"):
        return "true"
    if v in ("false", "no", "错误", "否", "错", "不对", "f"):
        return "false"
    if v in ("unknown", "未知", "不确定", "不确定", "?"):
        return "unknown"
    # If it's already one of the three canonical values, return as-is
    if v in ("true", "false", "unknown"):
        return v
    # Unknown verdict string → treat as unknown
    return "unknown"


def reason_with_qwen(
    q: QuestionRecord,
    evidence_text: str,
    qwen_client: Any,
    difficulty: str = "medium",
    use_self_consistency: bool = False,
) -> dict[str, Any]:
    """Main entry point: reason about a question with domain-specialized prompting.

    Args:
        q: Question record.
        evidence_text: Structured evidence text.
        qwen_client: QwenClient instance.
        difficulty: Question difficulty (easy/medium/hard).
        use_self_consistency: If True, runs a 2nd pass for hard questions.

    Returns:
        {
            "qid": str, "answer": str, "mode": str,
            "judgments": list[dict], "reasoning": str,
            "confidence": float,
            "prompt_tokens": int, "completion_tokens": int
        }
    """
    if not qwen_client or not qwen_client.available():
        return _fallback_result(q, "Qwen client unavailable")

    # Build domain-specialized prompt
    from agent.reasoning.prompts.domain_prompts import build_reasoning_prompt

    messages = build_reasoning_prompt(
        question=q.question,
        options=q.options,
        answer_format=q.answer_format,
        evidence_text=evidence_text,
        domain=q.domain,
        qid=q.qid,
    )

    # Primary reasoning call
    result = _single_reasoning_call(q, messages, evidence_text, qwen_client, difficulty)

    # Self-consistency for hard questions (optional)
    if use_self_consistency and difficulty == "hard":
        result2 = _single_reasoning_call(
            q, messages, evidence_text, qwen_client, difficulty,
            temperature=0.3,  # Non-zero for diverse second path
        )
        # If answers agree, keep the higher-confidence one
        if result["answer"] != result2["answer"]:
            # Disagreement — prefer higher confidence
            if result2.get("confidence", 0) > result.get("confidence", 0):
                result = result2
            result["mode"] = "self_consistent"
            result["_consistency_note"] = (
                f"Paths disagreed: {result.get('answer')} vs {result2.get('answer')}"
            )
        else:
            result["mode"] = "self_consistent_agree"
            result["_consistency_note"] = "Both paths agreed"

    return result


def _single_reasoning_call(
    q: QuestionRecord,
    messages: list[dict[str, str]],
    evidence_text: str,
    qwen_client: Any,
    difficulty: str,
    temperature: float | None = None,
) -> dict[str, Any]:
    """Execute a single Qwen reasoning call and parse the result.

    Args:
        temperature: Optional temperature override. If None, uses the
                     model router's default (0.0 for reasoning).
    """
    try:
        extra_kwargs: dict[str, Any] = {}
        if temperature is not None:
            extra_kwargs["temperature"] = temperature

        data = qwen_client.chat_json_for_stage(
            messages,
            stage="option_judge",
            difficulty=difficulty,
            max_tokens=4096,
            **extra_kwargs,
        )

        # Handle array responses
        if isinstance(data, list):
            data = data[0] if (data and isinstance(data[0], dict)) else {}
        if not isinstance(data, dict):
            data = {}

        usage = data.pop("_usage", {})

        # Extract fields
        judgments = data.get("judgments", [])
        reasoning = data.get("reasoning", data.get("reasoning_chain", ""))
        raw_answer = data.get("final_answer", "")

        # Ensure all options have judgments
        all_judgments = _ensure_all_options_judged(judgments, q.options)

        # Determine and normalize answer
        answer = _resolve_answer(raw_answer, all_judgments, q.answer_format)

        # Compute confidence
        confidence = _compute_confidence(all_judgments)

        return {
            "qid": q.qid,
            "answer": answer,
            "mode": "qwen_reasoned",
            "judgments": all_judgments,
            "reasoning": reasoning,
            "confidence": confidence,
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
        }

    except Exception as e:
        import traceback
        logger.warning("Primary reasoning failed for %s: %s", q.qid, str(e)[:200])
        traceback.print_exc()

        # Retry #1: Same domain prompt, truncated evidence
        try:
            from agent.reasoning.prompts.domain_prompts import get_domain_system_prompt
            import json as _json

            # Truncate evidence to 3000 chars (likely too long caused failure)
            short_evidence = (evidence_text[:3000] + "\n...(已截断)") if len(evidence_text) > 3000 else evidence_text

            user_data = {
                "qid": q.qid,
                "answer_format": q.answer_format,
                "question": q.question,
                "options": q.options,
                "evidence": short_evidence,
            }
            retry_messages = [
                {"role": "system", "content": get_domain_system_prompt(q.domain)},
                {"role": "user", "content": _json.dumps(user_data, ensure_ascii=False)},
            ]

            data = qwen_client.chat_json_for_stage(
                retry_messages,
                stage="option_judge",
                difficulty=difficulty,
                max_tokens=4096,
            )
            if isinstance(data, list):
                data = data[0] if (data and isinstance(data[0], dict)) else {}
            if not isinstance(data, dict):
                data = {}

            usage = data.pop("_usage", {})
            judgments = data.get("judgments", [])
            raw_answer = data.get("final_answer", "")
            all_judgments = _ensure_all_options_judged(judgments, q.options)
            answer = _resolve_answer(raw_answer, all_judgments, q.answer_format)

            logger.info("Retry #1 succeeded for %s: answer=%s", q.qid, answer)
            return {
                "qid": q.qid,
                "answer": answer,
                "mode": "qwen_reasoned_retry",
                "judgments": all_judgments,
                "reasoning": data.get("reasoning", ""),
                "confidence": _compute_confidence(all_judgments),
                "prompt_tokens": usage.get("prompt_tokens", 0),
                "completion_tokens": usage.get("completion_tokens", 0),
            }
        except Exception as e2:
            logger.warning("Retry #1 failed for %s: %s", q.qid, str(e2)[:200])

            # Retry #2: Bare prompt + non-zero temperature (last resort)
            try:
                from agent.reasoning.prompts.domain_prompts import _BASE_INSTRUCTIONS
                import json as _json

                short_evidence = (evidence_text[:2000] + "\n...(已截断)") if len(evidence_text) > 2000 else evidence_text
                user_data = {
                    "qid": q.qid,
                    "answer_format": q.answer_format,
                    "question": q.question,
                    "options": q.options,
                    "evidence": short_evidence,
                }
                last_messages = [
                    {"role": "system", "content": _BASE_INSTRUCTIONS},
                    {"role": "user", "content": _json.dumps(user_data, ensure_ascii=False)},
                ]

                data = qwen_client.chat_json_for_stage(
                    last_messages,
                    stage="option_judge",
                    difficulty=difficulty,
                    max_tokens=4096,
                    temperature=0.1,  # Non-zero for possible recovery
                )
                if isinstance(data, list):
                    data = data[0] if (data and isinstance(data[0], dict)) else {}
                if not isinstance(data, dict):
                    data = {}

                usage = data.pop("_usage", {})
                judgments = data.get("judgments", [])
                raw_answer = data.get("final_answer", "")
                all_judgments = _ensure_all_options_judged(judgments, q.options)
                answer = _resolve_answer(raw_answer, all_judgments, q.answer_format)

                logger.info("Retry #2 succeeded for %s: answer=%s", q.qid, answer)
                return {
                    "qid": q.qid,
                    "answer": answer,
                    "mode": "qwen_reasoned_retry2",
                    "judgments": all_judgments,
                    "reasoning": data.get("reasoning", ""),
                    "confidence": _compute_confidence(all_judgments),
                    "prompt_tokens": usage.get("prompt_tokens", 0),
                    "completion_tokens": usage.get("completion_tokens", 0),
                }
            except Exception:
                logger.error("All retries exhausted for %s", q.qid)
                return _fallback_result(q, str(e)[:100])


# ============================================================================
# Answer resolution & validation
# ============================================================================

def _ensure_all_options_judged(
    judgments: list[dict[str, Any]],
    options: dict[str, str],
) -> list[dict[str, Any]]:
    """Ensure every option has a judgment entry."""
    judged_opts = {j.get("option", ""): j for j in judgments}
    all_judgments = []
    for letter in sorted(options.keys()):
        if letter in judged_opts:
            all_judgments.append(judged_opts[letter])
        else:
            all_judgments.append({
                "option": letter,
                "verdict": "unknown",
                "confidence": 0.3,
                "evidence_ids": [],
                "calculation": "",
                "reason": "模型未输出该选项判断",
            })
    return all_judgments


def _resolve_answer(
    raw_answer: str,
    judgments: list[dict[str, Any]],
    answer_format: str,
) -> str:
    """Resolve and normalize the final answer."""
    # If raw_answer is valid, cross-validate against judgments
    if raw_answer and all(c in "ABCDabcd" for c in raw_answer):
        answer = raw_answer.upper()
        # Sort for multi-select
        if answer_format == "multi":
            answer = "".join(sorted(set(answer)))
        # Cross-validate: if answer contradicts judgments, trust judgments
        true_opts = [j.get("option") for j in judgments
                     if _normalize_verdict(j.get("verdict")) == "true"]
        if true_opts:
            if answer_format == "mcq" and answer not in true_opts:
                # Raw answer contradicts all true judgments — trust judgments
                if len(true_opts) == 1:
                    logger.warning(
                        "raw_answer=%s contradicts judgments, trusting judgments: %s",
                        answer, true_opts[0])
                    return true_opts[0]
                # Multiple true: pick highest confidence
                best = max((j for j in judgments if j.get("option") in true_opts),
                          key=lambda j: j.get("confidence", 0))
                logger.warning(
                    "raw_answer=%s contradicts judgments, trusting highest confidence: %s",
                    answer, best.get("option", ""))
                return best.get("option", answer)
            elif answer_format == "multi":
                # In multi-select, include all true options not in answer
                missing = [o for o in true_opts if o not in answer]
                if missing:
                    answer = "".join(sorted(set(list(answer) + missing)))
        return answer

    # Derive from judgments
    if answer_format == "multi":
        true_opts = sorted([
            j.get("option", "") for j in judgments
            if _normalize_verdict(j.get("verdict")) == "true"
        ])
        if true_opts:
            return "".join(true_opts)
        # Fallback: highest confidence
        best = max(judgments, key=lambda j: j.get("confidence", 0))
        return best.get("option", "")

    elif answer_format == "tf":
        true_j = [j for j in judgments if _normalize_verdict(j.get("verdict")) == "true"]
        if true_j:
            return max(true_j, key=lambda j: j.get("confidence", 0)).get("option", "A")
        # No true option → pick highest confidence
        best = max(judgments, key=lambda j: j.get("confidence", 0))
        return best.get("option", "B")

    else:  # mcq
        true_j = [j for j in judgments if _normalize_verdict(j.get("verdict")) == "true"]
        if len(true_j) == 1:
            return true_j[0].get("option", "")
        elif len(true_j) > 1:
            # Multiple true — pick highest confidence, break ties by evidence count
            def _tiebreaker(j: dict[str, Any]) -> tuple[float, int, int]:
                evidence_count = len(j.get("evidence_ids", []))
                reason_len = len(j.get("reason", ""))
                return (j.get("confidence", 0), evidence_count, reason_len)
            best = max(true_j, key=_tiebreaker)
            return best.get("option", "")
        else:
            # No true — pick highest confidence, break ties by evidence count
            def _tiebreaker2(j: dict[str, Any]) -> tuple[float, int, int]:
                evidence_count = len(j.get("evidence_ids", []))
                reason_len = len(j.get("reason", ""))
                return (j.get("confidence", 0), evidence_count, reason_len)
            best = max(judgments, key=_tiebreaker2)
            return best.get("option", "")


def _compute_confidence(judgments: list[dict[str, Any]]) -> float:
    """Compute overall confidence using geometric mean."""
    import math

    confidences = [j.get("confidence", 0.5) for j in judgments]
    if not confidences:
        return 0.5

    clamped = [max(v, 0.01) for v in confidences]
    try:
        return math.exp(sum(math.log(v) for v in clamped) / len(clamped))
    except (ValueError, OverflowError):
        return sum(confidences) / len(confidences)


# ============================================================================
# Fallback
# ============================================================================

def _fallback_result(
    q: QuestionRecord,
    error_msg: str = "",
) -> dict[str, Any]:
    """Return a safe fallback result.

    IMPORTANT: Does NOT default to 'A'. Instead marks all options unknown
    and picks the highest-confidence option from what evidence suggests.
    """
    judgments = []
    for letter in sorted(q.options.keys()):
        judgments.append({
            "option": letter,
            "verdict": "unknown",
            "confidence": 0.3,
            "evidence_ids": [],
            "calculation": "",
            "reason": error_msg or "Reasoning unavailable",
        })

    # For fallback, pick a non-deterministic answer based on question structure
    # to avoid systemic bias toward A
    answer = _derive_fallback_answer(q)

    return {
        "qid": q.qid,
        "answer": answer,
        "mode": "fallback",
        "judgments": judgments,
        "reasoning": "",
        "confidence": 0.0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
    }


def _derive_fallback_answer(q: QuestionRecord) -> str:
    """Derive a fallback answer that avoids systemic A-bias.

    Strategy: use option text length + keyword overlap. When scores are
    close (<5% difference), use question-hash-based tiebreaker to avoid
    always picking the same option.
    """
    import re
    import hashlib

    scores: dict[str, float] = {}
    for letter, opt_text in q.options.items():
        score = float(len(opt_text))
        q_words = set(re.findall(r'[一-鿿]{2,4}', q.question))
        o_words = set(re.findall(r'[一-鿿]{2,4}', opt_text))
        overlap = len(q_words & o_words)
        score += overlap * 10
        scores[letter] = score

    if not scores:
        return "A"

    # Find best score
    best_score = max(scores.values())
    top_options = [k for k, v in scores.items() if v >= best_score * 0.95]

    if len(top_options) == 1:
        return top_options[0]

    # Tiebreaker: use question hash to deterministically pick among close options
    q_hash = int(hashlib.md5(q.question.encode()).hexdigest()[:8], 16)
    return sorted(top_options)[q_hash % len(top_options)]


# ============================================================================
# Post-processing (rule-based, no API call)
# ============================================================================

def post_process_answer(
    answer: str,
    judgments: list[dict[str, Any]],
    answer_format: str,
    options: dict[str, str],
    domain: str = "",
    confidence: float = 0.0,
) -> dict[str, Any]:
    """Rule-based answer post-processing without additional API calls.

    Checks:
    1. Format validity (right letters, right order)
    2. Internal consistency (no contradictory options selected)
    3. Evidence traceability (each selected option has cited evidence)

    Args:
        domain: Domain identifier for domain-specific contradiction pairs.
        confidence: Overall answer confidence, used to decide revision threshold.
    """
    issues = []
    normalized = answer

    # 1. Format check
    valid_letters = set("ABCD")
    if not answer:
        issues.append("空答案")
        normalized = _derive_fallback_answer_from_judgments(judgments, answer_format)
    elif not all(c in valid_letters for c in answer):
        # Strip invalid chars
        cleaned = "".join(c for c in answer.upper() if c in valid_letters)
        if cleaned:
            normalized = "".join(sorted(set(cleaned))) if answer_format == "multi" else cleaned[0]
            issues.append(f"格式修正: {answer} → {normalized}")
        else:
            normalized = _derive_fallback_answer_from_judgments(judgments, answer_format)
            issues.append("无效答案格式")

    # 2. Consistency check (for multi-select)
    if answer_format == "multi" and len(normalized) > 1:
        contradiction_pairs = _find_contradictions(normalized, judgments, domain=domain)
        if contradiction_pairs:
            issues.append(f"选项矛盾: {contradiction_pairs}")

    # 3. Traceability check
    for letter in normalized:
        judgment = next((j for j in judgments if j.get("option") == letter), None)
        if judgment and not judgment.get("evidence_ids"):
            issues.append(f"选项{letter}缺乏证据引用")

    # Revision threshold: lower from >1 to >=1, but only when confidence is low
    # to avoid unnecessary API calls for minor format fixes
    needs_revision = (
        len(issues) >= 1 and (confidence < 0.65 or len(issues) > 1)
    )

    return {
        "answer": normalized,
        "issues": issues,
        "needs_revision": needs_revision,
    }


def _derive_fallback_answer_from_judgments(
    judgments: list[dict[str, Any]],
    answer_format: str,
) -> str:
    """Derive answer from judgments when format is invalid."""
    if answer_format == "multi":
        true_opts = sorted([
            j.get("option", "") for j in judgments
            if _normalize_verdict(j.get("verdict")) == "true"
        ])
        return "".join(true_opts) if true_opts else ""
    else:
        true_j = [j for j in judgments if _normalize_verdict(j.get("verdict")) == "true"]
        if true_j:
            return max(true_j, key=lambda j: j.get("confidence", 0)).get("option", "")
        best = max(judgments, key=lambda j: j.get("confidence", 0))
        return best.get("option", "")


def _find_contradictions(
    answer: str,
    judgments: list[dict[str, Any]],
    domain: str = "",
) -> list[str]:
    """Detect contradictory option pairs in a multi-select answer.

    Uses both generic contradiction pairs and domain-specific pairs
    from domain_playbooks.
    """
    # Common contradiction patterns in Chinese financial questions
    contradiction_keywords: list[tuple[str, str]] = [
        ("增长", "下降"), ("上升", "下跌"), ("增加", "减少"),
        ("高于", "低于"), ("超过", "不足"), ("大于", "小于"),
        ("正确", "错误"), ("合规", "违规"), ("可以", "不得"),
        ("应当", "无须"), ("必须", "无需"),
    ]

    # Merge domain-specific contradiction pairs from playbooks
    if domain:
        try:
            from agent.reasoning.domain_playbooks import get_contradiction_pairs
            domain_pairs = get_contradiction_pairs(domain)
            for pos_list, neg_list in domain_pairs:
                for pos_kw in pos_list:
                    for neg_kw in neg_list:
                        contradiction_keywords.append((pos_kw, neg_kw))
        except ImportError:
            pass

    pairs = []
    for i, a in enumerate(answer):
        for b in answer[i + 1:]:
            ja = next((j for j in judgments if j.get("option") == a), None)
            jb = next((j for j in judgments if j.get("option") == b), None)
            if not ja or not jb:
                continue
            ra = ja.get("reason", "")
            rb = jb.get("reason", "")
            for kw_a, kw_b in contradiction_keywords:
                if kw_a in ra and kw_b in rb:
                    pairs.append(f"{a}-{b}: {kw_a}vs{kw_b}")

    return pairs
