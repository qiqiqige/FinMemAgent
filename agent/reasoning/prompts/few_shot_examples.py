from __future__ import annotations

"""Few-shot examples for in-context learning.

25 complete examples: 5 per domain (financial_reports, regulatory, insurance,
financial_contracts, research).

Each example is a dict with keys:
  question, options, evidence_abbreviated, correct_judgments, correct_answer
"""

# ============================================================================
# Financial Reports (财报) — 5 examples
# ============================================================================

FINANCIAL_REPORTS_EXAMPLES = [
    {
        "question": "2025年公司营业收入相比2024年变化情况如何？",
        "options": {
            "A": "增长了10%以上",
            "B": "下降了5%以上",
            "C": "增长了不到5%",
            "D": "基本持平",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] (来源: 2025年报第四节) 2025年度公司实现营业收入6023.15亿元，"
            "较上年同期5430.28亿元增长10.92%。\n"
            "[E2] (来源: 2024年报第四节) 2024年度公司实现营业收入5430.28亿元。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1", "E2"],
             "calculation": "增长率=(6023.15-5430.28)/5430.28=10.92%",
             "reason": "E1明确披露2025年营收6023.15亿较2024年5430.28亿增长10.92%，超过10%"},
            {"option": "B", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "实际增长10.92%而非下降"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "实际增长10.92%超过5%"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "10.92%的增长不属于基本持平"},
        ],
        "correct_answer": "A",
    },
    {
        "question": "根据年报，公司2025年研发投入占营业收入的比例约为多少？",
        "options": {
            "A": "约3%",
            "B": "约5%",
            "C": "约8%",
            "D": "约12%",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] (来源: 2025年报) 2025年研发投入为485.76亿元。\n"
            "[E2] (来源: 2025年报) 2025年营业收入为6023.15亿元。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1", "E2"],
             "calculation": "占比=485.76/6023.15=8.06%",
             "reason": "实际占比8.06%而非3%"},
            {"option": "B", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1", "E2"],
             "calculation": "",
             "reason": "实际占比8.06%而非5%"},
            {"option": "C", "verdict": "true", "confidence": 0.90,
             "evidence_ids": ["E1", "E2"],
             "calculation": "占比=485.76/6023.15=8.06%",
             "reason": "研发投入485.76亿占营收6023.15亿的8.06%≈8%"},
            {"option": "D", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1", "E2"],
             "calculation": "",
             "reason": "实际占比8.06%而非12%"},
        ],
        "correct_answer": "C",
    },
    {
        "question": "以下哪些指标在2025年实现了同比增长？（多选）",
        "options": {
            "A": "营业收入",
            "B": "净利润",
            "C": "研发投入",
            "D": "资产负债率",
        },
        "answer_format": "multi",
        "evidence_abbreviated": (
            "[E1] 2025年营业收入6023.15亿元，同比增长10.92%。\n"
            "[E2] 2025年净利润856.23亿元，较上年760.15亿元增长12.64%。\n"
            "[E3] 2025年研发投入485.76亿元，同比增长15.3%。\n"
            "[E4] 2025年末资产负债率65.2%，较上年末67.8%下降2.6个百分点。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "E1明确显示营业收入同比增长10.92%"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E2"],
             "calculation": "增长率=(856.23-760.15)/760.15=12.64%",
             "reason": "E2显示净利润同比增长12.64%"},
            {"option": "C", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E3"],
             "calculation": "",
             "reason": "E3明确显示研发投入同比增长15.3%"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E4"],
             "calculation": "",
             "reason": "E4显示资产负债率下降2.6个百分点，非增长"},
        ],
        "correct_answer": "ABC",
    },
    {
        "question": "公司2025年经营性现金流是否为正？",
        "options": {
            "A": "是",
            "B": "否",
        },
        "answer_format": "tf",
        "evidence_abbreviated": (
            "[E1] 2025年经营活动产生的现金流量净额为1234.56亿元，"
            "较上年1089.34亿元增长13.33%。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "E1显示经营活动现金流量净额1234.56亿为正数"},
            {"option": "B", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "E1明确显示现金流为正"},
        ],
        "correct_answer": "A",
    },
    {
        "question": "公司2025年资产负债率相比2024年的变化情况是？",
        "options": {
            "A": "上升了",
            "B": "下降了",
            "C": "保持不变",
            "D": "无法判断",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 2025年末资产负债率为65.2%。\n"
            "[E2] 2024年末资产负债率为67.8%。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1", "E2"],
             "calculation": "变化=65.2%-67.8%=-2.6个百分点",
             "reason": "资产负债率从67.8%降至65.2%，下降2.6个百分点"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1", "E2"],
             "calculation": "变化=65.2%-67.8%=-2.6个百分点",
             "reason": "65.2%较67.8%下降2.6个百分点，确认下降"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1", "E2"],
             "calculation": "",
             "reason": "数据有明确变化非保持不变"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1", "E2"],
             "calculation": "",
             "reason": "两年度数据齐全可判断"},
        ],
        "correct_answer": "B",
    },
]

# ============================================================================
# Regulatory (监管法规) — 5 examples
# ============================================================================

REGULATORY_EXAMPLES = [
    {
        "question": "根据《公司法》，股份有限公司董事会会议应当有多少以上的董事出席方可举行？",
        "options": {
            "A": "全体董事的过半数",
            "B": "全体董事的三分之二以上",
            "C": "全体董事的四分之三以上",
            "D": "全体董事",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 《中华人民共和国公司法》第一百一十一条：董事会每年度至少召开两次会议，"
            "每次会议应当于会议召开十日前通知全体董事和监事。董事会会议应当有过半数的董事出席方可举行。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "E1第111条明确规定过半数董事出席方可举行"},
            {"option": "B", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "法条规定过半数非三分之二"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "法条规定过半数非四分之三"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "法条要求过半数非全体"},
        ],
        "correct_answer": "A",
    },
    {
        "question": "根据《保险法》，投保人对哪些人员具有保险利益？（多选）",
        "options": {
            "A": "本人",
            "B": "配偶、子女、父母",
            "C": "前项以外与投保人有抚养关系的家庭其他成员",
            "D": "与投保人有劳动关系的劳动者",
        },
        "answer_format": "multi",
        "evidence_abbreviated": (
            "[E1] 《保险法》第三十一条：投保人对下列人员具有保险利益：（一）本人；"
            "（二）配偶、子女、父母；（三）前项以外与投保人有抚养、赡养或者扶养关系的"
            "家庭其他成员、近亲属；（四）与投保人有劳动关系的劳动者。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "E1第31条第一项明确规定本人"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "E1第31条第二项明确列出配偶子女父母"},
            {"option": "C", "verdict": "true", "confidence": 0.90,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "E1第31条第三项包含有抚养关系的家庭成员"},
            {"option": "D", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "E1第31条第四项明确列出有劳动关系的劳动者"},
        ],
        "correct_answer": "ABCD",
    },
    {
        "question": "根据《证券法》，上市公司年度报告应当在每一会计年度结束之日起几个月内报送？",
        "options": {
            "A": "2个月",
            "B": "3个月",
            "C": "4个月",
            "D": "6个月",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 《证券法》第七十九条：上市公司、公司债券上市交易的公司、"
            "股票在国务院批准的其他全国性证券交易场所交易的公司，应当在每一会计年度"
            "结束之日起四个月内，报送并公告年度报告。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条明确为四个月非两个月"},
            {"option": "B", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条明确为四个月非三个月"},
            {"option": "C", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1第79条明确年度报告应在四个月内报送"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条明确为四个月非六个月"},
        ],
        "correct_answer": "C",
    },
    {
        "question": "根据法规，保险公司对每一危险单位的最大损失范围所承担的责任不得超过其实有资本金加公积金总和的多少？",
        "options": {
            "A": "5%",
            "B": "10%",
            "C": "15%",
            "D": "20%",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 《保险法》第一百零三条：保险公司对每一危险单位，即对一次保险事故"
            "可能造成的最大损失范围所承担的责任，不得超过其实有资本金加公积金总和的"
            "百分之十；超过的部分应当办理再保险。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条明确为10%非5%"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1第103条明确规定不得超过10%"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条明确为10%非15%"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条明确为10%非20%"},
        ],
        "correct_answer": "B",
    },
    {
        "question": "根据《公司法》，公司为公司股东或者实际控制人提供担保的，必须经什么程序？",
        "options": {
            "A": "董事会决议",
            "B": "股东会或者股东大会决议",
            "C": "监事会决议",
            "D": "法定代表人决定",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 《公司法》第十六条：公司为公司股东或者实际控制人提供担保的，"
            "必须经股东会或者股东大会决议。前款规定的股东或者受前款规定的实际控制人"
            "支配的股东，不得参加前款规定事项的表决。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条明确为股东会决议非董事会"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1第16条明确必须经股东会或股东大会决议"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条未提及监事会决议"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条明确为股东会非单个法定代表人"},
        ],
        "correct_answer": "B",
    },
]

# ============================================================================
# Insurance (保险) — 5 examples
# ============================================================================

INSURANCE_EXAMPLES = [
    {
        "question": "某终身寿险产品条款约定，若被保险人在60岁前身故，给付基本保险金额的150%。被保险人55岁身故时基本保险金额为100万元，应给付多少？",
        "options": {
            "A": "100万元",
            "B": "150万元",
            "C": "160万元",
            "D": "200万元",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] XX终身寿险条款第5.1条：若被保险人在年满60周岁前身故，"
            "本公司按基本保险金额的150%给付身故保险金。\n"
            "[E2] 保单信息：被保险人55岁，基本保险金额100万元。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1", "E2"],
             "calculation": "赔付=100万×150%=150万",
             "reason": "触发条件满足应赔付150万非100万"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1", "E2"],
             "calculation": "赔付=100万×150%=150万",
             "reason": "55岁<60岁触发150%条款，100万×150%=150万"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1", "E2"],
             "calculation": "",
             "reason": "条款约定150%非160%"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1", "E2"],
             "calculation": "",
             "reason": "条款约定150%非200%"},
        ],
        "correct_answer": "B",
    },
    {
        "question": "保险条款中约定'投保人应当如实告知'，以下哪些情况下保险人有权解除合同？（多选）",
        "options": {
            "A": "投保人故意不履行如实告知义务",
            "B": "投保人因重大过失未履行如实告知义务，足以影响保险人决定是否承保",
            "C": "投保人因一般过失未告知与承保无关的事项",
            "D": "投保人故意隐瞒与保险标的有关的重要事实",
        },
        "answer_format": "multi",
        "evidence_abbreviated": (
            "[E1] 《保险法》第十六条：投保人故意或者因重大过失未履行前款规定的如实告知义务，"
            "足以影响保险人决定是否同意承保或者提高保险费率的，保险人有权解除合同。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确故意不如实告知可以解除"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确重大过失+影响承保可以解除"},
            {"option": "C", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "一般过失且无关承保不满足解除条件"},
            {"option": "D", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "故意隐瞒重要事实属于故意不告知情形"},
        ],
        "correct_answer": "ABD",
    },
    {
        "question": "某保险产品条款约定：'自合同成立之日起两年内，被保险人自杀的，保险人不承担给付保险金的责任'。被保险人在合同成立一年半后自杀，保险人是否承担给付责任？",
        "options": {
            "A": "承担",
            "B": "不承担",
        },
        "answer_format": "tf",
        "evidence_abbreviated": (
            "[E1] XX保险条款第3.2条：自合同成立之日起两年内，被保险人自杀的，"
            "保险人不承担给付保险金的责任，但应当按照合同约定退还保险单的现金价值。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "一年半在两年内，条款明确不承担给付责任"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "合同成立一年半(18个月)<2年，适用免责条款"},
        ],
        "correct_answer": "B",
    },
    {
        "question": "关于保险合同中免责条款的说明义务，以下说法正确的是？",
        "options": {
            "A": "保险人对所有合同条款均需明确说明",
            "B": "保险人仅对免责条款需提示并明确说明",
            "C": "投保人自行阅读合同即可免除保险人说明义务",
            "D": "无须说明",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 《保险法》第十七条：订立保险合同，采用保险人提供的格式条款的，"
            "保险人向投保人提供的投保单应当附格式条款，保险人应当向投保人说明合同的内容。"
            "对保险合同中免除保险人责任的条款，保险人在订立合同时应当在投保单、保险单"
            "或者其他保险凭证上作出足以引起投保人注意的提示，并对该条款的内容以书面或者"
            "口头形式向投保人作出明确说明；未作提示或者明确说明的，该条款不产生效力。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条区分了说明和提示+明确说明两种义务"},
            {"option": "B", "verdict": "true", "confidence": 0.90,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1第17条明确免责条款需提示+明确说明"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条未规定阅读可免除说明义务"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "法条明确规定有说明义务"},
        ],
        "correct_answer": "B",
    },
    {
        "question": "分红保险的红利分配来源包括哪些？（多选）",
        "options": {
            "A": "死差益",
            "B": "利差益",
            "C": "费差益",
            "D": "退保益",
        },
        "answer_format": "multi",
        "evidence_abbreviated": (
            "[E1] 《分红保险管理暂行办法》：分红保险的红利来源于死差益、利差益和费差益"
            "所产生的可分配盈余。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确红利来源于死差益"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确红利来源于利差益"},
            {"option": "C", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确红利来源于费差益"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "办法明确只列三种差益，不含退保益"},
        ],
        "correct_answer": "ABC",
    },
]

# ============================================================================
# Financial Contracts (金融合同) — 5 examples
# ============================================================================

FINANCIAL_CONTRACTS_EXAMPLES = [
    {
        "question": "某债券发行文件约定票面利率为3.5%，每年付息一次。若投资者持有面值100万元，每年可获得多少利息？",
        "options": {
            "A": "3.5万元",
            "B": "35万元",
            "C": "1.75万元",
            "D": "7万元",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] XX债券发行文件：本期债券票面利率为3.5%，每年付息一次，"
            "每张面值100元。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "年利息=100万×3.5%=3.5万元",
             "reason": "100万×3.5%=3.5万元/年"},
            {"option": "B", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "35万是3.5%的10倍计算错误"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "1.75万是半年利息计算错误"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "7万是3.5%的2倍计算错误"},
        ],
        "correct_answer": "A",
    },
    {
        "question": "根据合同条款，借款人发生以下哪些情形时，贷款人有权宣布贷款提前到期？（多选）",
        "options": {
            "A": "未按期支付利息",
            "B": "提供虚假财务信息",
            "C": "擅自改变贷款用途",
            "D": "法定代表人正常变更并通知贷款人",
        },
        "answer_format": "multi",
        "evidence_abbreviated": (
            "[E1] 贷款合同第12条(违约事件)：下列任一事件构成违约：(a)借款人未按期支付"
            "到期应付的利息或本金；(b)借款人在合同项下所作的任何陈述或保证被证明为"
            "不真实、不准确或不完整；(c)借款人擅自改变本合同约定的贷款用途。\n"
            "[E2] 合同第14条：借款人法定代表人变更的，应当在变更后5个工作日内通知贷款人。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1条款(a)明确未按期付息构成违约"},
            {"option": "B", "verdict": "true", "confidence": 0.90,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1条款(b)虚假陈述构成违约"},
            {"option": "C", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1条款(c)明确擅自改变用途构成违约"},
            {"option": "D", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E2"], "calculation": "",
             "reason": "法定代表人正常变更且通知不属于违约事件"},
        ],
        "correct_answer": "ABC",
    },
    {
        "question": "某合同约定担保金额为500万元，若债务人违约，担保人承担的最高责任是多少？",
        "options": {
            "A": "不超过500万元",
            "B": "无条件承担全部债务",
            "C": "按债务人偿债能力确定",
            "D": "由法院裁定",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 保证合同第3条：保证人同意为债务人在主合同项下的债务提供连带责任保证，"
            "保证最高金额为人民币500万元整。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确保证最高金额500万元"},
            {"option": "B", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "合同约定了500万上限非无条件"},
            {"option": "C", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "合同未提及按偿债能力确定"},
            {"option": "D", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "合同明确约定了上限无需法院裁定"},
        ],
        "correct_answer": "A",
    },
    {
        "question": "以下关于票面利率和到期收益率的说法，正确的是？",
        "options": {
            "A": "票面利率和到期收益率始终相等",
            "B": "溢价发行时到期收益率低于票面利率",
            "C": "折价发行时到期收益率低于票面利率",
            "D": "到期收益率与发行价格无关",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 债券定价原理：当债券价格高于面值(溢价)时，到期收益率<票面利率；"
            "当债券价格低于面值(折价)时，到期收益率>票面利率。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1说明两者在溢价/折价时不同"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确溢价时到期收益率<票面利率"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "折价时到期收益率>票面利率，选项说反了"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "发行价格直接影响到期收益率"},
        ],
        "correct_answer": "B",
    },
    {
        "question": "债券持有人会议决议需要多少表决权通过方可生效？",
        "options": {
            "A": "出席会议的债券持有人所持表决权的过半数",
            "B": "全部债券持有人的过半数",
            "C": "出席会议的债券持有人所持表决权的三分之二以上",
            "D": "发行人和持有人协商确定",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 债券持有人会议规则第8条：债券持有人会议决议须经出席会议的债券持有人"
            "所持表决权的过半数通过方可生效。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1第8条明确出席会议表决权过半数"},
            {"option": "B", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "是出席会议的过半非全部持有人"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "过半非三分之二"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "规则明确过半非协商确定"},
        ],
        "correct_answer": "A",
    },
]

# ============================================================================
# Research (研报) — 5 examples
# ============================================================================

RESEARCH_EXAMPLES = [
    {
        "question": "根据研报预测，A公司2026年营业收入预计增长多少？",
        "options": {
            "A": "约5%",
            "B": "约10%",
            "C": "约15%",
            "D": "约20%",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] XX证券研报：我们预测A公司2026年营业收入将达到6926.62亿元，"
            "较2025年实际值6023.15亿元增长约15%。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1"],
             "calculation": "预测增长=(6926.62-6023.15)/6023.15=15.0%",
             "reason": "实际预测增长约15%非5%"},
            {"option": "B", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "实际预测增长约15%非10%"},
            {"option": "C", "verdict": "true", "confidence": 0.90,
             "evidence_ids": ["E1"],
             "calculation": "预测增长=(6926.62-6023.15)/6023.15=15.0%",
             "reason": "E1研报预测增长约15%"},
            {"option": "D", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1"],
             "calculation": "",
             "reason": "实际预测增长约15%非20%"},
        ],
        "correct_answer": "C",
    },
    {
        "question": "研报中关于CAGR的计算，以下说法正确的是？",
        "options": {
            "A": "CAGR是算术平均增长率",
            "B": "CAGR=(终值/初值)^(1/n)-1",
            "C": "CAGR等于各年增长率之和除以年数",
            "D": "CAGR只适用于收益率为正的资产",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] CAGR(复合年增长率)计算公式：CAGR = (终值/初值)^(1/n) - 1，"
            "其中n为年数。CAGR反映了从期初到期末的几何平均增长率。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "CAGR是几何平均非算术平均"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确CAGR=(终值/初值)^(1/n)-1"},
            {"option": "C", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "那是算术平均增长率非CAGR"},
            {"option": "D", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "CAGR适用于任何初值终值"},
        ],
        "correct_answer": "B",
    },
    {
        "question": "研报中关于行业分析，以下哪些属于波特五力模型的分析维度？（多选）",
        "options": {
            "A": "供应商的议价能力",
            "B": "购买者的议价能力",
            "C": "潜在进入者的威胁",
            "D": "政府监管力度",
        },
        "answer_format": "multi",
        "evidence_abbreviated": (
            "[E1] 研报行业分析章节：采用波特五力模型分析行业竞争格局，五力包括："
            "供应商的议价能力、购买者的议价能力、潜在进入者的威胁、替代品的威胁、"
            "同业竞争者的竞争程度。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确五力包括供应商议价能力"},
            {"option": "B", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确五力包括购买者议价能力"},
            {"option": "C", "verdict": "true", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "E1明确五力包括潜在进入者威胁"},
            {"option": "D", "verdict": "false", "confidence": 0.95,
             "evidence_ids": ["E1"], "calculation": "",
             "reason": "政府监管力度不在波特五力中"},
        ],
        "correct_answer": "ABC",
    },
    {
        "question": "某研报给出A公司2025年EPS预测为0.85元，实际EPS为0.92元。预测误差约为多少？",
        "options": {
            "A": "约-8%",
            "B": "约-7.6%",
            "C": "约8.2%",
            "D": "约7.6%",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 研报预测：A公司2025年EPS为0.85元。\n"
            "[E2] 年报实际：A公司2025年EPS为0.92元。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1", "E2"],
             "calculation": "误差=(0.85-0.92)/0.92=-7.6%",
             "reason": "预测偏低约7.6%非8%"},
            {"option": "B", "verdict": "true", "confidence": 0.90,
             "evidence_ids": ["E1", "E2"],
             "calculation": "误差=(0.85-0.92)/0.92=-7.6%",
             "reason": "预测较实际低7.6%"},
            {"option": "C", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1", "E2"],
             "calculation": "",
             "reason": "预测偏低非偏高，误差方向相反"},
            {"option": "D", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1", "E2"],
             "calculation": "",
             "reason": "方向错误，预测值是偏低非偏高"},
        ],
        "correct_answer": "B",
    },
    {
        "question": "多份研报对B公司的评级如下，综合来看B公司的投资建议偏向？",
        "options": {
            "A": "强烈买入",
            "B": "买入",
            "C": "持有/中性",
            "D": "卖出",
        },
        "answer_format": "mcq",
        "evidence_abbreviated": (
            "[E1] 券商甲研报：给予B公司「买入」评级，目标价45元。\n"
            "[E2] 券商乙研报：给予B公司「增持」评级，目标价42元。\n"
            "[E3] 券商丙研报：给予B公司「买入」评级，目标价48元。"
        ),
        "correct_judgments": [
            {"option": "A", "verdict": "false", "confidence": 0.85,
             "evidence_ids": ["E1", "E2", "E3"], "calculation": "",
             "reason": "买方评级为主但无强烈买入"},
            {"option": "B", "verdict": "true", "confidence": 0.85,
             "evidence_ids": ["E1", "E2", "E3"], "calculation": "",
             "reason": "两买入一增持综合偏买入"},
            {"option": "C", "verdict": "false", "confidence": 0.85,
             "evidence_ids": ["E1", "E2", "E3"], "calculation": "",
             "reason": "非持有/中性，整体偏正面"},
            {"option": "D", "verdict": "false", "confidence": 0.90,
             "evidence_ids": ["E1", "E2", "E3"], "calculation": "",
             "reason": "无卖方评级，整体偏正面"},
        ],
        "correct_answer": "B",
    },
]

# ============================================================================
# Master index
# ============================================================================

ALL_FEW_SHOT_EXAMPLES: dict[str, list[dict]] = {
    "financial_reports": FINANCIAL_REPORTS_EXAMPLES,
    "regulatory": REGULATORY_EXAMPLES,
    "insurance": INSURANCE_EXAMPLES,
    "financial_contracts": FINANCIAL_CONTRACTS_EXAMPLES,
    "research": RESEARCH_EXAMPLES,
}


def get_few_shot_examples(domain: str, max_examples: int = 2) -> list[dict]:
    """Return few-shot examples for the given domain.

    Args:
        domain: One of financial_reports, regulatory, insurance,
                financial_contracts, research.
        max_examples: Maximum number of examples to return (default 2).
    """
    examples = ALL_FEW_SHOT_EXAMPLES.get(
        domain,
        FINANCIAL_REPORTS_EXAMPLES,  # default fallback
    )
    return examples[:max_examples]


def format_few_shot_for_prompt(examples: list[dict]) -> str:
    """Format few-shot examples as a string for inclusion in a prompt."""
    parts: list[str] = []
    for i, ex in enumerate(examples, 1):
        parts.append(f"""【Few-shot 示例{i}】
题目: {ex['question']}
选项: {ex['options']}
题型: {ex['answer_format']}
证据摘要: {ex['evidence_abbreviated']}
正确判断: {ex['correct_judgments']}
正确答案: {ex['correct_answer']}""")
    return "\n\n".join(parts)


# ============================================================================
# Negative Examples — common mistakes to avoid
# ============================================================================

NEGATIVE_EXAMPLES = [
    {
        "mistake": "混淆合并报表与母公司报表数据",
        "scenario": "题目问A公司，证据中同时出现'A公司(合并口径)'和'A公司(母公司口径)'数据，使用了母公司报表数据来回答关于集团整体的问题",
        "correction": "务必匹配题目要求的统计口径。问'集团/合并'用合并报表，问'母公司'用母公司报表",
    },
    {
        "mistake": "将预测值(E/预计)当作实际值",
        "scenario": "证据中标注'预计2025年营收增长15%'(E)，但题目问的是'实际2025年营收增长'，直接用了预测值",
        "correction": "严格区分：标注E/预计/预测的是预测值，标注A/实际/实现的才是实际值",
    },
    {
        "mistake": "忽略单位差异直接比较",
        "scenario": "证据A显示'营收6023.15亿元'，证据B显示'营收543028000000元'，未统一单位就判断6023.15>543028000000",
        "correction": "所有数值比较前必须统一单位：亿元=10^8，万元=10^4，元=1",
    },
    {
        "mistake": "多选漏选或过度选择",
        "scenario": "4个选项中2个有明确证据支持，但只选了1个（漏选）；或者1个选项证据不足却放入了答案（多选）",
        "correction": "每个选项独立判断，不受其他选项影响。多选答案包含所有verdict=true的选项",
    },
    {
        "mistake": "置信度与证据强度不匹配",
        "scenario": "仅有间接关联证据却给0.95置信度；或证据直接陈述却只给0.5",
        "correction": "0.95=直接陈述, 0.85=简单推导, 0.70=一步推理, 0.50=间接相关, 0.30=几乎无证据",
    },
]


def get_negative_examples(max_examples: int = 2) -> list[dict]:
    """Return negative examples showing common mistakes."""
    return NEGATIVE_EXAMPLES[:max_examples]


def format_negative_examples_for_prompt(examples: list[dict]) -> str:
    """Format negative examples showing what NOT to do."""
    parts: list[str] = []
    for i, ex in enumerate(examples, 1):
        parts.append(
            f"【⚠️ 常见错误{i}】{ex['mistake']}\n"
            f"错误场景: {ex['scenario']}\n"
            f"正确做法: {ex['correction']}"
        )
    return "\n\n".join(parts)
