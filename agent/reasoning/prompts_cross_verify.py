"""Experiment B (Cross Verification) prompt templates."""

from __future__ import annotations

from agent.reasoning.prompts import DOMAIN_ROLES, format_evidence
from agent.schemas import Question, RetrievalResult


def build_refute_judge_messages(
    question: Question,
    option_key: str,
    option_text: str,
    evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """Skeptic judge B prompt: actively look for contradictions."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融文档审计专家。")
    evidence_text = format_evidence(evidence)
    user = f"""你是一名审计师，你的任务是检查以下选项是否可能存在错误或与原文矛盾。

原题: {question.question}
待检查选项: {option_key}. {option_text}

证据:
{evidence_text}

只输出 JSON:
{{
  "option": "{option_key}",
  "relation": "support|refute|insufficient",
  "confidence": 0到1之间的小数,
  "contradiction_evidence": ["发现矛盾的证据编号，如[1]"],
  "reason": "不超过80字"
}}

审计规则:
- 如果证据中没有任何与选项矛盾的内容 → relation=support
- 如果发现证据明确与选项矛盾 → relation=refute，必须引用矛盾证据编号
- 如果证据不足以判断 → relation=insufficient
- 你的默认立场是"待验证"，而非"错误"
- 不得使用外部知识，不得臆造矛盾
"""
    return [
        {"role": "system", "content": f"{role} 你负责审计证据，寻找与选项的矛盾。"},
        {"role": "user", "content": user},
    ]


def build_arbitration_messages(
    question: Question,
    option_key: str,
    option_text: str,
    verdict_a: str,
    reason_a: str,
    verdict_b: str,
    reason_b: str,
    merged_evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """Arbitration prompt when judges A and B disagree."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答首席专家。")
    evidence_text = format_evidence(merged_evidence)
    user = f"""两位专家对以下选项的判断存在分歧，请你作为首席仲裁官做出最终裁决。

原题: {question.question}
争议选项: {option_key}. {option_text}

专家A 认为: {verdict_a}
理由: {reason_a}

专家B 认为: {verdict_b}
理由: {reason_b}

全部证据（合并双方证据来源）:
{evidence_text}

只输出 JSON:
{{
  "option": "{option_key}",
  "relation": "support|refute|insufficient",
  "confidence": 0到1之间的小数,
  "arbitration_rationale": "不超过100字，必须说明采纳哪方意见及原因",
  "key_evidence_ids": ["决定性证据编号"]
}}

仲裁规则:
- 以原始证据为最终依据，不因专家 confidence 高低而偏信
- 如果一方有明确的原文引用而另一方没有，采信有引用的一方
- 如果双方都有有效引用但解读不同，重新审视原文语境
- 不得使用外部知识
"""
    return [
        {"role": "system", "content": f"{role} 你负责证据分歧仲裁，以原文为最终标准。"},
        {"role": "user", "content": user},
    ]


def build_tf_debiased_messages(
    question: Question,
    supporting_evidence: list[RetrievalResult],
    refuting_evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """Debiased TF prompt: forces both-side evidence listing before verdict."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答专家。")
    support_text = format_evidence(supporting_evidence) if supporting_evidence else "（未检索到支持性证据）"
    refute_text = format_evidence(refuting_evidence) if refuting_evidence else "（未检索到反驳性证据）"
    user = f"""请判断以下题干是否成立。你必须先列出支持和不支持的证据，再给出最终判断。

题干: {question.question}

支持题干成立的证据:
{support_text}

反驳题干成立的证据:
{refute_text}

只输出 JSON:
{{
  "support_summary": "一句话概括支持题干的关键证据，如无则写'无'",
  "refute_summary": "一句话概括反驳题干的关键证据，如无则写'无'",
  "answer": "A或B",
  "confidence": 0到1之间的小数,
  "reason": "基于证据权重的最终判断，不超过60字"
}}

规则:
- A = 题干正确，B = 题干错误
- 必须同时列出支持和反驳证据，不可只列一方
- 基于证据权重判断，而非默认偏向任何一方
- 证据不足时选择最可能答案并降低 confidence
- 不要编造证据
"""
    return [
        {"role": "system", "content": f"{role} 你必须先列正反证据再判定，不得有默认偏向。"},
        {"role": "user", "content": user},
    ]
