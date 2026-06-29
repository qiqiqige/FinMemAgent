"""金融/保险领域同义词映射 — Financial term synonym mappings organized by domain.

Used by solvers to expand retrieval queries with domain-appropriate
alternative phrasings, improving BM25 recall for multi-select options.
Covers five domains: financial_contracts, regulatory, insurance,
financial_reports, and research.
"""

from __future__ import annotations

DOMAIN_SYNONYMS: dict[str, dict[str, list[str]]] = {
    "financial_contracts": {
        "发行规模": ["发行金额", "募集资金", "发行额度", "债券规模", "融资规模"],
        "发行期限": ["债券期限", "存续期限", "债券存续期"],
        "主体信用等级": ["主体评级", "发行人评级", "信用评级", "主体信用评级"],
        "债项评级": ["债券评级", "本期债券信用等级", "债项信用等级", "债项信用评级"],
        "票面利率": ["票息", "债券利率", "发行利率", "票面利息"],
        "还本付息": ["偿付", "兑付", "偿还", "还本", "付息"],
        "担保": ["保证", "增信", "担保人", "保证人", "担保方"],
        "募集资金用途": ["资金用途", "募集用途", "用款计划", "资金投向"],
        "承销商": ["主承销商", "承销团", "联席主承销商", "簿记管理人"],
        "受托管理人": ["债券受托管理人", "受托管理", "债券管理人"],
        "持有人会议": ["债券持有人会议", "债权人会议"],
        "违约": ["交叉违约", "预期违约", "违约事件", "加速到期"],
        "资产负债率": ["负债率", "杠杆率", "资产负债比率", "负债合计/资产总计"],
        "流动比率": ["流动比", "流动性比率"],
        "速动比率": ["速动比"],
        "净资产收益率": ["ROE", "净资产回报率", "权益回报率"],
    },
    "regulatory": {
        "施行日期": ["生效日期", "实施日期", "施行时间", "生效时间"],
        "备案": ["报告", "报送", "申报", "备案登记"],
        "核准": ["审批", "批准", "许可", "批复"],
        "尽职调查": ["客户尽职调查", "CDD", "客户身份识别"],
        "受益所有人": ["实际受益人", "UBO", "最终受益人", "实益拥有人"],
        "可疑交易": ["可疑交易报告", "STR", "异常交易"],
        "反洗钱": ["AML", "反恐怖融资", "CFT", "反洗钱反恐怖融资"],
        "处罚": ["罚款", "行政处罚", "监管措施", "惩戒"],
        "整改": ["限期整改", "责令改正", "整改要求"],
        "分支机构": ["分公司", "营业部", "子公司"],
        "高级管理人员": ["高管", "董事", "监事", "管理层"],
    },
    "insurance": {
        "保险责任": ["保障范围", "保险范围", "承保范围", "保险保障"],
        "等待期": ["观察期", "免责期", "等待期间"],
        "免赔额": ["扣除额", "自负额", "起付线"],
        "赔付比例": ["给付比例", "报销比例", "赔付率"],
        "保险金额": ["保额", "保险金限额", "赔付上限"],
        "犹豫期": ["冷却期", "犹豫期权利"],
        "现金价值": ["退保金", "解约金", "保单现金价值"],
        "续保": ["续期", "续约", "保单更新"],
        "健康告知": ["如实告知", "告知义务", "体检告知"],
        "责任免除": ["除外责任", "免责条款", "不保事项"],
    },
    "financial_reports": {
        "营业收入": ["营收", "主营业务收入", "营业总收入", "销售收入"],
        "营业成本": ["主营业务成本", "销售成本", "营业总成本"],
        "归母净利润": [
            "归属于母公司所有者的净利润", "归属母公司股东的净利润",
            "归属于上市公司股东的净利润", "归母净利",
        ],
        "经营活动现金流": [
            "经营性现金流", "经营活动产生的现金流量净额",
            "经营活动现金净流量", "经营现金流净额",
        ],
        "投资活动现金流": ["投资活动产生的现金流量净额", "投资现金流"],
        "筹资活动现金流": ["筹资活动产生的现金流量净额", "筹资现金流"],
        "研发投入": ["研发费用", "R&D支出", "研究开发支出", "研发支出"],
        "每股收益": ["EPS", "基本每股收益", "稀释每股收益"],
        "毛利率": ["销售毛利率", "营业毛利率"],
        "净利率": ["销售净利率", "净利润率"],
        "总资产": ["资产总计", "资产总额", "总资产额"],
        "净资产": ["所有者权益", "股东权益", "归属母公司所有者权益"],
        "应收账款": ["应收款项", "应收账款净额", "应收票据及应收账款"],
        "存货": ["库存", "存货净额"],
        "分红": ["派息", "股利", "利润分配", "现金分红", "股息"],
    },
    "research": {
        "市场份额": ["市占率", "市场占有率", "市场占比", "占有率"],
        "行业集中度": ["CR", "集中度", "行业集中率", "CR5", "CR10"],
        "增速": ["增长率", "同比增速", "同比增长率", "CAGR", "复合增速"],
        "景气度": ["行业景气", "景气指数", "行业周期"],
        "估值": ["PE", "PB", "市盈率", "市净率", "EV/EBITDA"],
    },
}


def expand_query_with_synonyms(
    query: str, domain: str, max_expansions: int = 3
) -> list[str]:
    """Generate alternative query strings by substituting known synonyms.

    Args:
        query: The original query text.
        domain: One of the five domain keys (e.g. "financial_contracts").
        max_expansions: Maximum number of variant queries to return.

    Returns:
        A list of query strings (may be empty if no synonyms match).
    """
    synonym_map = DOMAIN_SYNONYMS.get(domain, {})
    variants: list[str] = []
    for canonical, aliases in synonym_map.items():
        if canonical in query:
            for alias in aliases[:max_expansions]:
                if alias not in query:
                    variants.append(query.replace(canonical, alias))
    # 去重同时保持顺序
    seen: set[str] = set()
    unique: list[str] = []
    for v in variants:
        if v not in seen:
            seen.add(v)
            unique.append(v)
    return unique
