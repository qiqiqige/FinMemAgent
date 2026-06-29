"""Experiment C (Chain Reasoning) prompt templates."""

from __future__ import annotations

from agent.reasoning.prompts import DOMAIN_ROLES, format_evidence
from agent.schemas import Question, RetrievalResult


def build_fact_extraction_messages(
    question: Question,
    all_evidence: list[RetrievalResult],
    max_facts: int = 12,
) -> list[dict[str, str]]:
    """Step 1: Extract a structured fact table from all merged evidence."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答专家。")
    evidence_text = format_evidence(all_evidence)
    options = "\n".join(f"{key}. {value}" for key, value in sorted(question.options.items()))

    user = f"""请从以下证据中提取与题目相关的所有关键客观事实。不要判断选项真假，只提取事实。

题目: {question.question}
选项:
{options}

证据:
{evidence_text}

只输出 JSON:
{{
  "facts": [
    {{
      "id": 1,
      "fact": "精确的事实陈述，包含主体、数值、日期等",
      "chunk_id": "证据编号，如[1]",
      "relates_to": ["A", "B"],
      "type": "numeric|clause|definition|date|other"
    }}
  ],
  "unresolved_questions": ["证据中没有覆盖到的关键问题"]
}}

规则:
- 每条事实必须精确、可直接引用、不掺杂判断。
- relates_to 标注该事实与哪些选项相关。
- 限制 {max_facts} 条以内，优先提取与选项直接相关的事实。
- 如果某个选项完全没有相关事实，在 unresolved_questions 中注明。
- 不要编造事实，不要使用外部知识。
"""
    return [
        {"role": "system", "content": f"{role} 你是事实抽取器，只提取不判断。"},
        {"role": "user", "content": user},
    ]


def build_fact_based_option_judgement_messages(
    question: Question,
    option_key: str,
    option_text: str,
    facts: list[dict],
    option_evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """Step 2: Judge each option against the global fact table + option-specific evidence."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答专家。")
    import json as _json
    facts_text = _json.dumps(facts, ensure_ascii=False, indent=2)
    evidence_text = format_evidence(option_evidence)

    user = f"""请基于已提取的客观事实表，判断以下选项的真假。

题目: {question.question}
待判断选项: {option_key}. {option_text}

已提取的客观事实表:
{facts_text}

该选项的补充证据:
{evidence_text}

只输出 JSON:
{{
  "option": "{option_key}",
  "relation": "support|refute|insufficient",
  "confidence": 0到1之间的小数,
  "cited_fact_ids": [引用的客观事实ID列表],
  "reason": "不超过80字",
  "need_more_evidence": true或false
}}

规则:
- 优先基于客观事实表判断。如果事实表已包含足够信息，直接引用事实 ID。
- 如果事实表信息不足，再参考补充证据。
- 如果事实表和补充证据都不足，输出 insufficient 并 need_more_evidence=true。
- 不得使用外部知识。
"""
    return [
        {"role": "system", "content": f"{role} 你基于客观事实表逐选项判定。"},
        {"role": "user", "content": user},
    ]


def build_consistency_check_messages(
    question: Question,
    verdicts: dict[str, dict],
    facts: list[dict],
) -> list[dict[str, str]]:
    """Step 3: Cross-option logical consistency check."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答首席专家。")
    import json as _json
    verdicts_text = _json.dumps(verdicts, ensure_ascii=False, indent=2)
    facts_text = _json.dumps(facts, ensure_ascii=False, indent=2)
    options = "\n".join(f"{key}. {value}" for key, value in sorted(question.options.items()))

    user = f"""请对逐选项判定结果做一次全局一致性检查。

题目: {question.question}
选项:
{options}

逐选项判定:
{verdicts_text}

客观事实表:
{facts_text}

请检查:
1. 互斥检查: 是否有判定为 true 的选项在逻辑上互斥？
2. 等价检查: 是否有本质相同的选项却被判为不同结果？
3. 完备性检查: 是否有判定为 true 的选项缺乏事实支撑？

只输出 JSON:
{{
  "consistent": true或false,
  "conflicts": [
    {{
      "options": ["A", "C"],
      "issue": "互斥|等价|缺证据",
      "description": "具体矛盾描述",
      "correction": {{"A": "support", "C": "refute"}}
    }}
  ],
  "final_answer": "A或ABCD",
  "confidence": 0到1之间的小数,
  "reason": "不超过100字"
}}

规则:
- 如果有矛盾必须指出并修正。
- 最终答案必须满足格式要求（multi按字母排序，mcq/tf单字母）。
- 不得使用外部知识。
"""
    return [
        {"role": "system", "content": f"{role} 你负责全局一致性校验。"},
        {"role": "user", "content": user},
    ]
