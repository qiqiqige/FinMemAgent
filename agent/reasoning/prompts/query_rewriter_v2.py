from __future__ import annotations

"""Query Rewriter Prompt V2 — Question decomposition and query expansion.

Two functions:
1. decompose_question: Break complex questions into sub-questions
2. expand_query_terms: Generate domain-specific synonym expansions
"""

QUERY_DECOMPOSE_SYSTEM = """你是金融问答分解器。将复杂问题分解为独立的子问题，每个子问题对应一个可检索的事实。

【分解原则】
1. 跨文档比较问题 → 每个文档的独立事实查询
2. 数值计算问题 → 分解出需要的每个数值的查询
3. 条件判断问题 → 分解出条件查询和结论查询
4. 多实体比较 → 每个实体的独立查询

【示例】
问题: "2025年A公司净利润增长率是否高于B公司?"
分解:
  1. A公司2025年净利润
  2. A公司2024年净利润
  3. B公司2025年净利润
  4. B公司2024年净利润

【输出格式 — JSON数组】
{"sub_queries": ["子查询1", "子查询2", ...]}"""


QUERY_EXPAND_SYSTEM = """你是金融术语扩展器。为给定的检索词生成领域相关的同义词和替代表述。

【扩展原则】
1. 保持金融准确性，不要引入不相关术语
2. 优先使用正式金融术语
3. 包含常见的中文金融缩写和全称
4. 包含数字的不同表述形式

【输出格式 — JSON数组】
{"expanded_terms": ["原词", "同义词1", "全称", ...]}"""


# Domain-specific term expansion maps (used for fast rule-based expansion
# without Qwen calls)
DOMAIN_TERM_EXPANSIONS: dict[str, dict[str, list[str]]] = {
    "financial_reports": {
        "营收": ["营业收入", "营业总收入", "主营业务收入"],
        "净利": ["净利润", "归母净利润", "税后利润"],
        "负债率": ["资产负债率", "杠杆率"],
        "ROE": ["净资产收益率", "权益报酬率"],
        "ROA": ["总资产收益率"],
        "EPS": ["每股收益", "每股盈利"],
        "现金流": ["现金流量", "经营性现金流", "经营现金流"],
        "同比": ["同比增长", "较上年同期", "比上年同期"],
        "环比": ["环比增长", "较上期"],
        "扣非": ["扣除非经常性损益", "扣非净利润"],
        "研发": ["研发投入", "研发费用", "研发支出", "R&D"],
        "合并报表": ["合并口径", "合并财务报表"],
        "母公司": ["母公司报表", "母公司口径"],
    },
    "regulatory": {
        "必须": ["应当", "须", "必需"],
        "不得": ["严禁", "禁止", "不允许"],
        "决议": ["通过", "表决", "批准"],
        "担保": ["保证", "担保责任", "连带责任"],
        "应当": ["必须", "须", "理应"],
        "可以": ["允许", "有权", "能够"],
        "无需": ["不必", "不用", "无须"],
        "大会": ["股东会", "股东大会", "持有人会议"],
    },
    "insurance": {
        "保费": ["保险费", "保险费用", "期交保费", "趸交保费"],
        "给付": ["赔付", "赔偿", "支付保险金"],
        "现金价值": ["退保金", "保单现金价值"],
        "身故": ["死亡", "身故保险金", "死亡赔偿"],
        "告知": ["如实告知", "告知义务", "披露"],
        "等待期": ["观察期", "等待期间"],
        "免赔": ["免赔额", "绝对免赔额", "相对免赔额"],
        "犹豫期": ["冷静期", "犹豫期间"],
        "宽限期": ["宽限期间", "缴费宽限期"],
    },
    "financial_contracts": {
        "利率": ["票面利率", "年利率", "coupon", "利率"],
        "违约": ["违约事件", "交叉违约", "违约情形"],
        "担保": ["保证担保", "抵押担保", "质押担保"],
        "到期": ["到期日", "期限届满", "到期"],
        "评级": ["信用评级", "主体评级", "债项评级"],
        "回售": ["投资者回售权", "回售选择权"],
        "赎回": ["发行人赎回权", "赎回选择权"],
        "受托": ["受托管理人", "受托人"],
        "增信": ["增信措施", "信用增进", "担保"],
    },
    "research": {
        "预测": ["预计", "预估", "E", "预测值"],
        "评级": ["投资评级", "推荐评级", "股票评级"],
        "目标价": ["目标价格", "估值", "合理估值"],
        "CAGR": ["复合增长率", "年均增长率"],
        "实际": ["A", "实际值", "实现"],
        "行业": ["板块", "赛道", "细分领域"],
        "份额": ["市场份额", "市占率", "占比"],
        "估值": ["PE估值", "PB估值", "市盈率", "市净率"],
    },
    # Cross-domain general financial synonyms
    "_global": {
        "保费": ["保险费", "保险费用"],
        "营业收入": ["营收", "营业总收入"],
        "净利润": ["净利", "纯利"],
        "同比增长": ["同比", "较上年同期增长"],
        "环比增长": ["环比", "较上期增长"],
        "占比": ["比例", "份额", "比率"],
        "评级": ["信用评级", "投资评级", "主体评级"],
    },
}


def get_term_expansions(domain: str) -> dict[str, list[str]]:
    """Get the term expansion map for a given domain."""
    return DOMAIN_TERM_EXPANSIONS.get(
        domain, DOMAIN_TERM_EXPANSIONS["financial_reports"]
    )


def expand_query_rule_based(query: str, domain: str) -> list[str]:
    """Fast rule-based query expansion using domain term maps.

    Returns list of expanded query strings (original + variants).
    """
    expansions = get_term_expansions(domain)
    variants: list[str] = [query]
    for term, synonyms in expansions.items():
        if term in query:
            for syn in synonyms[:3]:  # Limit to 3 synonyms per term
                variants.append(query.replace(term, syn))
    return list(set(variants))  # dedup
