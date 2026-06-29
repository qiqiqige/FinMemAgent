"""对抗性验证两阶段提示词模板。

Prompt templates for the two-stage adversarial verification.
Stage 1 (Per-Option Refutation): The model acts as an external auditor trying
    to REFUTE each option's current verdict.
Stage 2 (Global Consistency): The model checks cross-option logical consistency
    and verifies the final answer matches individual verdicts.
"""

from __future__ import annotations

from agent.schemas import Question


def build_per_option_refutation_messages(
    question: Question,
    option_key: str,
    option_text: str,
    current_verdict: str,       # "support" / "refute" / "insufficient"
    verdict_reason: str,         # V14 对此判定给出的推理
    evidence_snippets: list[str],  # 该选项相关的证据文本
) -> list[dict[str, str]]:
    """Build messages for Stage 1: try to refute a single option's verdict.

    Args:
        question: the original question.
        option_key: "A", "B", "C", or "D".
        option_text: the full option text.
        current_verdict: V14's judgment for this option.
        verdict_reason: V14's reasoning for the verdict.
        evidence_snippets: evidence texts used to support/refute.

    Returns:
        List of chat messages for the Qwen API.
    """
    verdict_label = _verdict_label(current_verdict)
    evidence_block = "\n\n---\n".join(
        f"[证据 {i+1}] {(text[:800] + '...') if len(text) > 800 else text}"
        for i, text in enumerate(evidence_snippets[:8])
    )
    return [
        {
            "role": "system",
            "content": (
                "你是一位严格的外部审计员。你的任务是**主动寻找证据中的矛盾点**，"
                "尝试**反驳**当前对选项的判断。\n\n"
                "检查要点：\n"
                "1. 证据中是否有与判定结论**直接矛盾**的信息？\n"
                "2. 该选项涉及的关键实体/数值/条件是否在证据中**缺失**？\n"
                "3. 从证据到结论的推理链是否有**逻辑跳跃**或**过度推断**？\n"
                "4. 数值计算是否正确？（如有计算）\n\n"
                "返回紧凑 JSON（不要 Markdown fence）：\n"
                '{"refutation_found": true/false, '
                '"refutation_detail": "具体矛盾或漏洞描述", '
                '"refutation_strength": "strong/weak/none"}'
            ),
        },
        {
            "role": "user",
            "content": (
                f"题号：{question.qid}\n"
                f"题干：{question.question}\n\n"
                f"选项 {option_key}：{option_text}\n\n"
                f"当前判定：{verdict_label}\n"
                f"判定理由：{(verdict_reason[:600] + '...') if len(verdict_reason) > 600 else verdict_reason}\n\n"
                f"证据材料：\n{evidence_block}\n\n"
                "请逐条检查是否有矛盾、缺失或逻辑跳跃。"
            ),
        },
    ]


def build_global_consistency_messages(
    question: Question,
    all_verdicts: dict[str, dict],    # {"A": {"verdict": "support", "reason": "..."}, ...}
    current_answer: str,              # V14 最终答案 (如 "ABD")
) -> list[dict[str, str]]:
    """Build messages for Stage 2: cross-option consistency check.

    Args:
        question: the original question.
        all_verdicts: per-option verdict info from V14.
        current_answer: V14's assembled multi-choice answer.

    Returns:
        List of chat messages for the Qwen API.
    """
    verdict_lines = []
    for key in sorted(all_verdicts):
        v = all_verdicts[key]
        verdict_lines.append(
            f"选项{key}：判定={_verdict_label(v.get('verdict', 'insufficient'))}，"
            f"理由={v.get('reason', '无')[:200]}"
        )
    verdict_block = "\n".join(verdict_lines)
    return [
        {
            "role": "system",
            "content": (
                "你是一位逻辑一致性审计员。检查所有选项的判定结果是否自洽。\n\n"
                "检查要点：\n"
                "1. 多个\"支持\"的选项之间是否有**逻辑冲突**？\n"
                "2. 是否有选项因证据缺失被**误判为不支持**？\n"
                "3. 最终答案是否与各选项判定一致？\n"
                "   - 多选题：所有\"支持\"选项都在答案中，所有\"不支持\"选项都不在答案中\n"
                "   - 单选题：只有一个选项被选为答案\n\n"
                "返回紧凑 JSON（不要 Markdown fence）：\n"
                '{"inconsistency_found": true/false, '
                '"conflict_detail": "冲突描述（如有）", '
                '"suggested_answer": "修正后答案（仅当有冲突时填写，必须合法）", '
                '"reason": "修正原因"}'
            ),
        },
        {
            "role": "user",
            "content": (
                f"题号：{question.qid}（{question.answer_format}）\n"
                f"题干：{question.question}\n\n"
                f"各选项判定：\n{verdict_block}\n\n"
                f"最终答案：{current_answer}\n\n"
                "请检查跨选项一致性。"
            ),
        },
    ]


def _verdict_label(verdict: str) -> str:
    """Map internal verdict to Chinese label."""
    mapping = {
        "support": "支持（该选项正确）",
        "refute": "反驳（该选项错误）",
        "insufficient": "证据不足（无法判断）",
    }
    return mapping.get(verdict, str(verdict))


def extract_verdicts_from_result(answer_result: dict, question: Question) -> dict[str, dict]:
    """Extract per-option verdict information from a V14 answer result.

    V14 stores per-option verdicts in metadata depending on strategy:
    - claim_centric_multi / claim_centric_mcq: metadata.claim_runs
    - multi_logicrag: metadata.option_runs / option_verdicts
    - option_matrix: metadata.option_verdicts
    - basic: metadata may have no per-option data; fall back to raw_response.

    Returns:
        Dict mapping option_key to
        {"verdict": str, "reason": str, "evidence_texts": [str]}.
    """
    meta = answer_result.get("metadata", {})
    strategy = meta.get("strategy", "basic")

    def _extract_from_runs(runs: dict) -> dict[str, dict]:
        """Extract per-option verdicts from claim_runs or option_runs structure."""
        result = {}
        for opt_key in sorted(question.options):
            run = runs.get(opt_key, {})
            result[opt_key] = {
                "verdict": run.get("relation", "insufficient"),
                "reason": run.get("reason", "")[:600],
                "evidence_texts": _collect_evidence_for_option(
                    answer_result, run.get("evidence_chunk_ids", [])
                ),
            }
        return result

    # 按声明的策略类型路由
    if strategy.startswith("claim_centric"):
        claim_runs = meta.get("claim_runs", {})
        if claim_runs:
            return _extract_from_runs(claim_runs)

    if strategy in ("multi_logicrag", "option_matrix",
                    "v13_conservative_reconciled", "claim_centric_multi",
                    "claim_centric_mcq"):
        option_runs = meta.get("option_runs", {}) or meta.get("option_verdicts", {})
        if option_runs:
            return _extract_from_runs(option_runs)

    # 兜底：按字段存在性检测
    claim_runs = meta.get("claim_runs", {})
    if claim_runs:
        return _extract_from_runs(claim_runs)

    option_runs = meta.get("option_runs", {}) or meta.get("option_verdicts", {})
    if option_runs:
        return _extract_from_runs(option_runs)

    # 最后兜底：从 raw_response 解析
    return _fallback_verdicts_from_raw(
        answer_result.get("raw_response", ""), question
    )


def _collect_evidence_for_option(
    answer_result: dict, target_chunk_ids: list[str]
) -> list[str]:
    """Collect evidence texts matching given chunk_ids from the answer result."""
    evidence_items = answer_result.get("evidence", [])
    texts = []
    seen = set()
    for item in evidence_items:
        cid = item.get("chunk_id", "")
        if cid in target_chunk_ids and cid not in seen:
            texts.append(item.get("evidence_text", "")[:1000])
            seen.add(cid)
    # 无匹配时返回前 3 条证据文本
    if not texts:
        for item in evidence_items[:3]:
            texts.append(item.get("evidence_text", "")[:1000])
    return texts


def _fallback_verdicts_from_raw(raw_response: str, question: Question) -> dict[str, dict]:
    """Fallback: build minimal verdict dict when metadata has no per-option info."""
    result = {}
    for opt_key in sorted(question.options):
        result[opt_key] = {
            "verdict": "insufficient",
            "reason": f"no per-option verdict in {raw_response[:200]}",
            "evidence_texts": [],
        }
    return result
