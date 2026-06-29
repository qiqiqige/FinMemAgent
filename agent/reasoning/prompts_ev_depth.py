"""Experiment A (Evidence Depth) prompt templates."""

from __future__ import annotations

from agent.reasoning.prompts import DOMAIN_ROLES, format_evidence
from agent.schemas import Question, RetrievalResult


def build_ev_depth_verdict_messages(
    question: Question,
    option_key: str,
    option_text: str,
    evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """Evidence-depth verdict prompt: asks LLM to also output missing_evidence_hint."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答专家。")
    evidence_text = format_evidence(evidence)
    user = f"""请只依据给定证据判断一个候选选项是否正确，并说明仍需补充什么证据。

原题: {question.question}
待判断选项: {option_key}. {option_text}

证据:
{evidence_text}

只输出 JSON:
{{
  "option": "{option_key}",
  "relation": "support|refute|insufficient",
  "confidence": 0到1之间的小数,
  "support_evidence": ["证据编号，如[1]"],
  "refute_evidence": ["证据编号，如[2]"],
  "reason": "不超过80字",
  "missing_evidence_hint": "如果证据不足以确认该选项，描述还需要查找什么类型的信息，否则输出空字符串"
}}

规则:
- support 表示该选项准确，应进入多选答案。
- refute 表示证据明确说明该选项错误。
- insufficient 表示证据不足，不能用常识猜测。
- missing_evidence_hint 必须具体（如"需要找到XX文档中关于YY的条款"），不要泛泛而谈。
- 不得使用外部知识，不得编造证据编号。
- reason 必须引用关键原文事实。
"""
    return [
        {"role": "system", "content": f"{role} 你负责逐选项证据判断，必须输出缺失证据提示。"},
        {"role": "user", "content": user},
    ]


def build_gap_analysis_messages(
    question: Question,
    option_key: str,
    option_text: str,
    current_evidence: list[RetrievalResult],
    prior_verdict: str,
) -> list[dict[str, str]]:
    """Ask LLM to describe what specific evidence is missing to confirm or refute an option."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答专家。")
    evidence_text = format_evidence(current_evidence)
    user = f"""当前检索到的证据不足以确认选项 "{option_key}. {option_text}" 的真假（当前判断倾向: {prior_verdict}）。

原题: {question.question}

已检索证据:
{evidence_text}

请输出 2-4 个精确定向的检索查询（query），每个 query 都应能直接命中缺失的证据。

只输出 JSON:
{{
  "gap_queries": [
    "query1: 最可能找到所需证据的检索词",
    "query2: 从另一个角度查找"
  ],
  "rationale": "一句话说明缺失了什么类型的证据"
}}

规则:
- query 必须是可直接用于 BM25 检索的关键词组合，不是完整句子。
- 优先指向: 具体数值、条款编号、日期、主体名称、比较对象。
- 每个 query 指向不同的证据方向，避免同义重复。
"""
    return [
        {"role": "system", "content": f"{role} 你负责证据缺口分析，只输出可执行检索词。"},
        {"role": "user", "content": user},
    ]


def build_inverse_verify_messages(
    question: Question,
    option_key: str,
    option_text: str,
    original_evidence: list[RetrievalResult],
    new_evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """Inverse verification: show original + new supporting evidence to potentially flip verdict."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答专家。")
    original_text = format_evidence(original_evidence)
    new_text = format_evidence(new_evidence)
    user = f"""之前判断选项 "{option_key}. {option_text}" 可能为假，但补充检索发现了新证据。请重新判断。

原题: {question.question}

原始证据:
{original_text}

新发现证据:
{new_text}

只输出 JSON:
{{
  "option": "{option_key}",
  "relation": "support|refute|insufficient",
  "confidence": 0到1之间的小数,
  "verdict_changed": true或false,
  "reason": "不超过80字"
}}

规则:
- 如果新证据明确支持该选项，输出 relation=support, verdict_changed=true。
- 如果新证据仍然是反驳的，维持 refute。
- 如果新旧证据都不足，输出 insufficient。
- 不得编造证据，不得使用外部知识。
"""
    return [
        {"role": "system", "content": f"{role} 你负责复核新发现的证据是否改变判断。"},
        {"role": "user", "content": user},
    ]
