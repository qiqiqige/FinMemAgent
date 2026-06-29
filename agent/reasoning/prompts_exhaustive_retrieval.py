"""Scheme C (Exhaustive Retrieval) prompt templates.

Structured evidence judging: model must label each piece of evidence
as support/refute/irrelevant before giving a final verdict.
"""

from __future__ import annotations

from agent.reasoning.prompts import DOMAIN_ROLES, format_evidence
from agent.schemas import Question, RetrievalResult


def build_structured_judge_messages(
    question: Question,
    option_key: str,
    option_text: str,
    evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """Prompt that requires per-evidence labeling before final verdict."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答专家。")
    evidence_text = format_evidence(evidence)

    user = f"""请逐条审查以下证据，判断选项"{option_key}"是否成立。

原题: {question.question}
待判断选项: {option_key}. {option_text}

证据条目（每条已编号）:
{evidence_text}

请按以下格式输出 JSON:

{{
  "per_evidence_labels": [
    {{"evidence_id": "[1]", "label": "support|refute|irrelevant", "reason": "≤30字"}},
    {{"evidence_id": "[2]", "label": "support|refute|irrelevant", "reason": "≤30字"}}
  ],
  "option": "{option_key}",
  "relation": "support|refute|insufficient",
  "confidence": 0.0-1.0,
  "reason": "综合判断理由，≤80字，引用决定性证据编号"
}}

判定规则:
- support: 证据支持该选项成立
- refute: 证据明确否定该选项
- irrelevant: 证据与该选项无关或语焉不详
- 如果至少有一条 evidence 明确 support 且无 refute → relation=support
- 如果有 evidence 明确 refute → relation=refute
- 如果所有 evidence 都不足以判断 → relation=insufficient
- confidence 越高表示证据越充分、越明确
- 不得使用外部知识，只依据提供的证据判断
"""
    return [
        {"role": "system", "content": f"{role} 你逐条标注证据后做出综合判定。"},
        {"role": "user", "content": user},
    ]
