"""V19 Domain-Tuned prompt templates for insurance and financial_contracts.

Injects domain-specific judging criteria into the option verdict system prompt
to reduce systematic errors in the two weakest domains.
"""

from __future__ import annotations

from agent.reasoning.prompts import DOMAIN_ROLES, format_evidence
from agent.schemas import Question, RetrievalResult

# ---------------------------------------------------------------------------
# Domain-specific judging criteria (injected into system prompt)
# ---------------------------------------------------------------------------

INSURANCE_CRITERIA = """【保险条款判定准则】
你正在评估保险条款相关的选项。请严格遵守以下准则：
1. 优先确认证据来源的条款编号和章节归属（保险责任/责任免除/释义/保险金申请等）
2. 责任免除章节的证据只能用于支持"不保/除外"，不能用于支持保险责任成立
3. 条件语句（若...则...，在...情况下...）须完整满足所有条件才能判为true
4. 特别注意"除...外"、"但...不在此限"、"本公司不承担...责任"等例外/否定表述
5. 不同保险产品/条款版本之间的差异需要逐条对比，不可混用
6. 犹豫期、等待期、宽限期等时间概念需要精确匹配，近似不等于成立"""

CONTRACTS_CRITERIA = """【金融合同判定准则】
你正在评估金融合同/债券募集说明书相关的选项。请严格遵守以下准则：
1. 优先确认债券的基本发行要素：发行规模、期限、利率、信用评级、还本付息安排
2. 跨条款引用需追踪完整链路——被引用的条款本身可能还有引用
3. 不同发行期次的债券条款差异需要逐条对比，不可将一个期次的数据用于另一个期次
4. 担保/增信/抵押安排独立判断，不与债券发行条款混淆
5. 持有人会议、受托管理人、违约事件等属于独立章节，不应与发行条款混淆
6. 特别关注"但...除外"、"除非...否则"等条件的完整性"""


# ---------------------------------------------------------------------------
# Domain-tuned judge messages
# ---------------------------------------------------------------------------

def build_insurance_judge_messages(
    question: Question,
    option_key: str,
    option_text: str,
    evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """Option verdict judge prompt with insurance-specific criteria."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融保险条款分析专家。")
    evidence_text = format_evidence(evidence)

    user = f"""请根据以下证据，判断选项陈述是否正确。

原题: {question.question}
待评估选项: {option_key}. {option_text}

证据:
{evidence_text}

只输出 JSON:
{{
  "option": "{option_key}",
  "relation": "support|refute|insufficient",
  "confidence": 0到1之间的小数,
  "reason": "基于证据的判断理由，不超过80字"
}}

判定规则:
- support: 证据明确支持该选项陈述
- refute: 证据明确与选项陈述矛盾
- insufficient: 证据不足以判断（既不明确支持也不明确否定）
- 不得使用外部知识，严格以证据为依据"""

    return [
        {"role": "system", "content": f"{role}\n{INSURANCE_CRITERIA}"},
        {"role": "user", "content": user},
    ]


def build_contracts_judge_messages(
    question: Question,
    option_key: str,
    option_text: str,
    evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """Option verdict judge prompt with financial contracts-specific criteria."""
    role = DOMAIN_ROLES.get(question.domain, "你是金融合同分析专家。")
    evidence_text = format_evidence(evidence)

    user = f"""请根据以下证据，判断选项陈述是否正确。

原题: {question.question}
待评估选项: {option_key}. {option_text}

证据:
{evidence_text}

只输出 JSON:
{{
  "option": "{option_key}",
  "relation": "support|refute|insufficient",
  "confidence": 0到1之间的小数,
  "reason": "基于证据的判断理由，不超过80字"
}}

判定规则:
- support: 证据明确支持该选项陈述
- refute: 证据明确与选项陈述矛盾
- insufficient: 证据不足以判断（既不明确支持也不明确否定）
- 不得使用外部知识，严格以证据为依据"""

    return [
        {"role": "system", "content": f"{role}\n{CONTRACTS_CRITERIA}"},
        {"role": "user", "content": user},
    ]
