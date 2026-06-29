"""答案仲裁：合并 V14 原始答案与对抗性审查发现。

Answer resolution: merge V14 answer with adversarial review findings.
Uses a conservative merge matrix:
- No strong refutation + no inconsistency → keep V14
- Strong refutation OR inconsistency → adopt suggested answer (with validation)
- Weak refutation alone → keep V14 (conservative mode)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from agent.schemas import Question

VALID_LETTERS = set("ABCD")


@dataclass
class ResolvedAnswer:
    """Final answer after adversarial review resolution."""

    qid: str
    answer: str                    # 最终答案字符串
    kept_original: bool            # True 表示保留了 V14 原始答案
    modified: bool                 # True 表示答案被修改
    reason: str                    # 仲裁决策说明
    stage1_refutations: list[dict] = field(default_factory=list)
    stage2_result: dict = field(default_factory=dict)


def resolve_answer(
    question: Question,
    original_answer: str,
    stage1_results: list[dict],     # 每个选项一个 dict: {"option": "A", "refutation_found": bool, ...}
    stage2_result: dict,            # {"inconsistency_found": bool, "suggested_answer": str, ...}
    mode: str = "conservative",
) -> ResolvedAnswer:
    """Resolve final answer using the merge matrix.

    Merge matrix (conservative mode):
    | Stage 1            | Stage 2       | Action                        |
    |--------------------|---------------|-------------------------------|
    | No strong refute   | No conflict   | Keep V14                      |
    | No strong refute   | Conflict      | Adopt Stage-2 suggestion      |
    | Strong refute      | No conflict   | Adopt Stage-1 implied answer  |
    | Strong refute      | Conflict      | Adopt Stage-2 (global wins)   |

    Args:
        question: the original question.
        original_answer: V14's answer string (e.g. "ABD").
        stage1_results: per-option refutation results.
        stage2_result: global consistency check result.
        mode: "conservative" (ignore weak refutations) or "aggressive".

    Returns:
        ResolvedAnswer with final decision.
    """
    has_strong_refutation = any(
        r.get("refutation_strength") == "strong" and r.get("refutation_found")
        for r in stage1_results
    )
    has_weak_refutation = any(
        r.get("refutation_strength") == "weak" and r.get("refutation_found")
        for r in stage1_results
    )
    has_inconsistency = stage2_result.get("inconsistency_found", False)

    # 激进模式下弱反驳也计入有效反驳
    effective_refutation = has_strong_refutation or (
        mode == "aggressive" and has_weak_refutation
    )

    # --- 合并矩阵决策 ---
    if not effective_refutation and not has_inconsistency:
        # 无问题 → 保留 V14
        return ResolvedAnswer(
            qid=question.qid,
            answer=original_answer,
            kept_original=True,
            modified=False,
            reason="no refutation or inconsistency found",
            stage1_refutations=stage1_results,
            stage2_result=stage2_result,
        )

    # 构建建议答案
    suggested = ""
    suggestion_source = ""

    if has_inconsistency:
        suggested = _normalize_answer(
            str(stage2_result.get("suggested_answer", "")),
            question.answer_format,
        )
        suggestion_source = "stage2_consistency"
    else:
        # 根据 Stage-1 结果推导：翻转每个被强反驳的选项
        suggested = _derive_from_refutations(
            question, original_answer, stage1_results
        )
        suggestion_source = "stage1_refutation"

    # 验证建议答案的合法性
    if not _is_valid_answer(suggested, question):
        return ResolvedAnswer(
            qid=question.qid,
            answer=original_answer,
            kept_original=True,
            modified=False,
            reason=f"invalid suggested answer '{suggested}' from {suggestion_source}, keeping original",
            stage1_refutations=stage1_results,
            stage2_result=stage2_result,
        )

    if suggested == original_answer:
        return ResolvedAnswer(
            qid=question.qid,
            answer=original_answer,
            kept_original=True,
            modified=False,
            reason=f"suggested answer matches original despite refutation flag",
            stage1_refutations=stage1_results,
            stage2_result=stage2_result,
        )

    return ResolvedAnswer(
        qid=question.qid,
        answer=suggested,
        kept_original=False,
        modified=True,
        reason=f"changed from '{original_answer}' to '{suggested}' via {suggestion_source}",
        stage1_refutations=stage1_results,
        stage2_result=stage2_result,
    )


def _derive_from_refutations(
    question: Question,
    original_answer: str,
    stage1_results: list[dict],
) -> str:
    """Derive a new answer by flipping options that were strongly refuted.

    For each option that was 'support'ed and received a strong refutation,
    remove it from the answer. For each option that was 'refute'd and received
    a strong refutation OF the refutation, add it to the answer.
    """
    original_set = set(original_answer)
    new_set = set(original_set)

    for r in stage1_results:
        opt = r.get("option", "")
        if opt not in VALID_LETTERS:
            continue
        is_strong = r.get("refutation_strength") == "strong"
        refuted = r.get("refutation_found", False)
        if not (is_strong and refuted):
            continue

        original_verdict = r.get("original_verdict", "insufficient")
        if original_verdict == "support":
            # "支持" 判定被强反驳 → 该选项可能错误
            new_set.discard(opt)
        elif original_verdict in ("refute", "insufficient"):
            # "反驳/证据不足" 判定被强反驳 → 该选项可能正确
            new_set.add(opt)

    if question.answer_format == "multi":
        return "".join(sorted(new_set))
    else:
        # 单选：取第一个字母
        sorted_opts = sorted(question.options)
        for opt in sorted_opts:
            if opt in new_set:
                return opt
        return sorted_opts[0] if sorted_opts else "A"


def _normalize_answer(raw: str, answer_format: str) -> str:
    """Normalize an answer string to competition-compliant format."""
    letters = [c for c in raw.upper() if c in VALID_LETTERS]
    if not letters:
        return ""
    if answer_format == "multi":
        return "".join(sorted(set(letters)))
    return letters[0]


def _is_valid_answer(answer: str, question: Question) -> bool:
    """Check if an answer string is valid for the given question format."""
    if not answer:
        return False
    if question.answer_format == "multi":
        return all(c in VALID_LETTERS for c in answer) and len(answer) >= 1
    else:
        return len(answer) == 1 and answer in VALID_LETTERS
