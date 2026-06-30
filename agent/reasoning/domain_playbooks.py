from __future__ import annotations

"""Domain Reasoning Playbooks V2 — Rich per-domain instruction sets.

Key improvements over V1:
- 6-8 specialized rules per domain (was 2-4)
- Common metrics lists for targeted retrieval
- Few-shot example indices
- Calculation type declarations
- Contradiction keyword pairs for answer validation
"""

from typing import Any

# ============================================================================
# Financial Reports (财报)
# ============================================================================

FINANCIAL_REPORTS_PLAYBOOK: dict[str, Any] = {
    "retrieval_priority": ["table_cells", "metric_values", "fts"],
    "calculator_enabled": True,
    "calculation_types": ["yoy", "qoq", "ratio", "margin", "per_share", "absolute_change"],
    "common_metrics": [
        "营业收入", "营业成本", "净利润", "归母净利润", "扣非净利润",
        "资产负债率", "毛利率", "净利率", "ROE", "ROA", "EPS",
        "研发投入", "经营性现金流", "自由现金流",
        "总资产", "净资产", "少数股东权益",
    ],
    "few_shot_indices": [0, 1, 2],
    "special_rules": [
        "同公司跨年比较必须同时引用两个年度报告，不能只引用一年的数据",
        "单位必须统一归一化：将亿元/万元/元统一换算后比较，标注换算过程",
        "同比增长优先使用报告披露数据，缺失时才自行计算：(新-旧)/旧",
        "现金流量表、利润表、资产负债表数据不可混用——各表独立",
        "区分合并报表与母公司报表数据，优先使用合并报表",
        "收入确认注意IFRS 15/新收入准则下的确认时点",
        "研发投入区分费用化(利润表)与资本化(资产负债表)",
        "重要提示：如果两个来源数据冲突，以审计报告附注为准",
    ],
    "prompt_appendix": """【财报领域专项指导】
1. 单位归一化：将亿元/万元/元统一换算后比较，在calculation字段标注换算过程
2. 跨年比较：必须同时引用两个年度数据来源，不能只引用一年
3. 同比增长：优先使用报告披露值，仅当缺失时自行用(新-旧)/旧计算
4. 三表独立：现金流量表、利润表、资产负债表数据不可跨表混用
5. 合并优先：区分合并报表与母公司报表，默认使用合并报表数据
6. 数据冲突：年报审计数据 > 管理层讨论 > 行业对比数据
7. 研发投入：区分费用化研发支出(利润表)和开发支出资本化(资产负债表)
8. 常见陷阱：归母净利润≠净利润，基本每股收益≠稀释每股收益""",
    "contradiction_pairs": [
        (["增长", "上升", "提高", "增加"], ["下降", "减少", "降低", "萎缩"]),
        (["盈利", "净利润为正"], ["亏损", "净利润为负"]),
        (["高于", "超过"], ["低于", "不足"]),
        (["合并报表"], ["母公司报表"]),
    ],
}

# ============================================================================
# Regulatory (监管法规)
# ============================================================================

REGULATORY_PLAYBOOK: dict[str, Any] = {
    "retrieval_priority": ["clause_index", "fts", "obligation_terms"],
    "calculator_enabled": False,
    "calculation_types": [],
    "common_metrics": [
        "注册资本", "实缴资本", "净资产", "担保金额", "募集资金",
        "持股比例", "表决权比例", "出席比例",
    ],
    "few_shot_indices": [5, 6, 7],
    "special_rules": [
        "优先引用更具体、更晚修订、更直接相关的法条",
        "必须/无需/不得必须有明确法条原文支持，不得推理",
        "特别决议事项需出席表决权2/3以上通过，普通决议过半数",
        "法条施行日期必须早于题目场景时间，否则不适用",
        "法条未明确规定的一律判为unknown，不得用法理常识填补",
        "注意法律法规的层级效力：法律>行政法规>部门规章>自律规则",
        "新旧法冲突时以新法为准（特别规定除外）",
        "条款编号格式多样：第X条/第X款/第X项，注意精确匹配",
    ],
    "prompt_appendix": """【监管法规领域专项指导】
1. 严格原文主义：所有判断必须有法条原文支持，不得用法理常识推理
2. 法无规定=unknown：法条未明确规定的一律判unknown，不要猜测
3. 层级效力：法律 > 行政法规 > 部门规章 > 自律规则
4. 新旧适用：新法优于旧法，特别法优于一般法
5. 决议比例：特别决议=出席2/3以上，普通决议=出席过半数
6. 时间检查：法条施行日期必须早于题目场景时间
7. 条款精确：注意第X条/第X款/第X项的层级关系
8. 常见陷阱：公司法vs证券法要求不同，普通公司vs上市公司要求不同""",
    "contradiction_pairs": [
        (["应当", "必须", "须"], ["不得", "禁止", "不可"]),
        (["可以", "允许"], ["不得", "禁止"]),
        (["过半数", "二分之一以上"], ["三分之二以上", "四分之三以上"]),
        (["必须"], ["无需", "不必"]),
    ],
}

# ============================================================================
# Insurance (保险)
# ============================================================================

INSURANCE_PLAYBOOK: dict[str, Any] = {
    "retrieval_priority": ["clause_index", "fts", "formula_patterns"],
    "calculator_enabled": True,
    "calculation_types": ["ratio", "threshold", "yoy", "premium_formula"],
    "common_metrics": [
        "基本保险金额", "现金价值", "账户价值", "身故保险金",
        "生存保险金", "满期保险金", "退保金", "保险费",
        "等待期", "犹豫期", "宽限期", "保险期间",
        "免赔额", "赔付比例", "保险责任",
    ],
    "few_shot_indices": [10, 11, 12],
    "special_rules": [
        "先判断触发条件是否满足，再计算保险金金额",
        "产品间比较要保留每个产品的独立公式和参数列表",
        "严格区分基本保险金额、现金价值、账户价值、身故保险金——不可混淆",
        "注意年龄/性别/吸烟状态等风险因子对费率的影响",
        "等待期内发生保险事故，一般不承担保险责任",
        "如实告知义务：故意或重大过失未告知的，保险人可解除合同",
        "免责条款需保险人提示+明确说明，否则不产生效力",
        "分红险红利来源: 死差益+利差益+费差益（三差）",
    ],
    "prompt_appendix": """【保险领域专项指导】
1. 触发条件优先：先确认保险事故是否满足条款约定的触发条件
2. 金额概念区分：基本保险金额≠现金价值≠账户价值≠身故保险金≠满期保险金
3. 计算步骤：确认触发→确定计算基数→应用给付比例→累加/扣减→得结果
4. 时间关键点：等待期/犹豫期/宽限期/保险期间起止日期
5. 告知义务：故意/重大过失未告知→保险人可解除；一般过失→视情况
6. 免责条款：需提示+明确说明才生效（保险法第17条）
7. 分红三差：死差益、利差益、费差益
8. 常见陷阱：期交vs趸交保费不同，保额vs保费不同，现金价值≠已交保费""",
    "contradiction_pairs": [
        (["承担", "给付", "赔付"], ["不承担", "免除", "不赔付"]),
        (["应当告知", "如实告知"], ["无需告知"]),
        (["合同有效"], ["合同解除", "合同无效"]),
        (["等待期内"], ["等待期后"]),
    ],
}

# ============================================================================
# Financial Contracts (金融合同)
# ============================================================================

FINANCIAL_CONTRACTS_PLAYBOOK: dict[str, Any] = {
    "retrieval_priority": ["entity_index", "table_index", "fts"],
    "calculator_enabled": False,
    "calculation_types": ["ratio", "threshold", "absolute_change"],
    "common_metrics": [
        "票面利率", "发行金额", "担保金额", "到期日", "期限",
        "还本付息方式", "信用评级", "募集资金用途",
        "违约情形", "提前到期", "交叉违约",
    ],
    "few_shot_indices": [15, 16, 17],
    "special_rules": [
        "合同条款以原文为准，不得用金融常识或交易惯例替代",
        "债券简称相近时必须严格检查发行人全称和发行年份",
        "票面利率( coupon )与到期收益率( YTM )是两个不同概念，不可混淆",
        "担保方式区分：保证(人保) vs 抵押/质押(物保) — 权利义务不同",
        "违约事件条款逐条检查：不满足则不构成违约",
        "交叉违约：需同时满足主体关联+金额门槛+其他债务违约三个条件",
        "注意合同中的定义条款——术语可能在合同首部有专门定义",
        "计算利息时注意计息基准：实际/365、30/360、实际/实际",
    ],
    "prompt_appendix": """【金融合同领域专项指导】
1. 原文至上：合同条款以原文表述为准，不引入交易惯例
2. 债券识别：简称相近时严格核对发行人全称+发行年份+期数
3. 利率区分：票面利率(计算利息) vs 到期收益率(衡量回报) — 不同概念
4. 担保类型：保证担保(人保) vs 抵押质押担保(物保) — 权利义务不同
5. 违约判定：逐条核对违约事件条款，不满足任何一条即不构成违约
6. 交叉违约三要件：主体关联+金额门槛+其他债务违约，缺一不可
7. 定义条款：合同首部可能有术语专门定义（如"重大不利变化"的定义）
8. 常见陷阱：连带保证vs一般保证，担保期间vs诉讼时效，利息vs罚息""",
    "contradiction_pairs": [
        (["违约", "触发违约"], ["未违约", "不构成违约"]),
        (["连带责任"], ["一般保证"]),
        (["固定利率"], ["浮动利率"]),
    ],
}

# ============================================================================
# Research (研报)
# ============================================================================

RESEARCH_PLAYBOOK: dict[str, Any] = {
    "retrieval_priority": ["entity_index", "metric_values", "fts"],
    "calculator_enabled": True,
    "calculation_types": ["yoy", "ratio", "threshold", "cagr", "margin"],
    "common_metrics": [
        "营业收入预测", "净利润预测", "EPS预测", "目标价",
        "投资评级", "PE估值", "PB估值", "CAGR",
        "行业增速", "市场份额", "毛利率预测",
    ],
    "few_shot_indices": [20, 21, 22],
    "special_rules": [
        "严格区分预测值(E/预计)与历史实际值——这是研报判断的第一准则",
        "多份研报对比时，按公司/行业实体拆分独立检索，不要混在一起",
        "注意CAGR计算的基期和报告期：(终值/初值)^(1/n)-1",
        "同一家券商可能在不同时间对同一公司给出不同评级——以最新为准",
        "预测数据的置信度天然低于历史数据，判为true需要更充分的证据",
        "区分绝对估值(DCF/DDM)和相对估值(PE/PB/PS)方法",
        "注意研报发布日期——事件之后发布的研报可能已包含该事件影响",
        "评级术语映射：买入/增持→偏正面，中性/持有→中性，减持/卖出→偏负面",
    ],
    "prompt_appendix": """【研报领域专项指导】
1. 预测vs历史第一条：E/预计/预测值 vs 实际值 — 严格区分，这是研报判断第一准则
2. 多研报对比：按公司/行业实体拆分独立检索，再汇总对比
3. CAGR计算：(终值/初值)^(1/n)-1，注意基期=初值所在年度，报告期=终值所在年度
4. 评级时效：同一券商对同一公司以最新评级报告为准
5. 预测谨慎：预测数据的置信度天然低于历史数据，需要更充分证据才能判true
6. 估值方法：绝对估值(DCF) vs 相对估值(PE/PB)，可比公司选择影响结论
7. 时间线：注意研报发布日期是否在题目事件之前（事前预测vs事后评价）
8. 常见陷阱：卖方研报可能有乐观偏差，不同券商覆盖范围和假设不同""",
    "contradiction_pairs": [
        (["买入", "增持", "推荐"], ["卖出", "减持", "回避"]),
        (["增长", "上升"], ["下降", "萎缩"]),
        (["预测", "预计", "E"], ["实际", "实现"]),
        (["高于预期"], ["低于预期"]),
    ],
}

# ============================================================================
# Master playbook registry
# ============================================================================

DOMAIN_PLAYBOOKS: dict[str, dict[str, Any]] = {
    "financial_reports": FINANCIAL_REPORTS_PLAYBOOK,
    "regulatory": REGULATORY_PLAYBOOK,
    "insurance": INSURANCE_PLAYBOOK,
    "financial_contracts": FINANCIAL_CONTRACTS_PLAYBOOK,
    "research": RESEARCH_PLAYBOOK,
}


def get_playbook(domain: str) -> dict[str, Any]:
    """Get the full domain playbook."""
    return DOMAIN_PLAYBOOKS.get(domain, FINANCIAL_REPORTS_PLAYBOOK)


def get_prompt_appendix(domain: str) -> str:
    """Get the rich domain-specific prompt appendix."""
    playbook = get_playbook(domain)
    return playbook.get("prompt_appendix", "")


def is_calculator_enabled(domain: str) -> bool:
    """Check if deterministic calculator should be used for this domain."""
    playbook = get_playbook(domain)
    return bool(playbook.get("calculator_enabled", False))


def get_calculation_types(domain: str) -> list[str]:
    """Get supported calculation types for a domain."""
    playbook = get_playbook(domain)
    return playbook.get("calculation_types", [])


def get_retrieval_priority(domain: str) -> list[str]:
    """Get retrieval path priority order for a domain."""
    playbook = get_playbook(domain)
    return playbook.get("retrieval_priority", ["fts"])


def get_contradiction_pairs(domain: str) -> list[tuple[list[str], list[str]]]:
    """Get contradiction keyword pairs for answer consistency checking."""
    playbook = get_playbook(domain)
    return playbook.get("contradiction_pairs", [])


def get_common_metrics(domain: str) -> list[str]:
    """Get common financial metrics for a domain."""
    playbook = get_playbook(domain)
    return playbook.get("common_metrics", [])


def get_special_rules(domain: str) -> list[str]:
    """Get the special rules for a domain."""
    playbook = get_playbook(domain)
    return playbook.get("special_rules", [])
