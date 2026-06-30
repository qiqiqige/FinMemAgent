from __future__ import annotations

"""Regression test suite — fixed test cases that must always pass.

10 hand-crafted questions with known answers, expected evidence,
and expected reasoning patterns. Run before every code change to
verify no regression.
"""

# Each test case includes:
#   qid, domain, question, options, answer_format, gold_answer,
#   expected_evidence_keywords (must appear in top retrieved chunks),
#   expected_reasoning_patterns (should appear in reasoning_chain)

REGRESSION_TEST_CASES = [
    # ======== Financial Reports (3 cases) ========
    {
        "qid": "regression_fin_001",
        "domain": "financial_reports",
        "question": "根据2025年年报，公司营业收入约为多少亿元？",
        "options": {
            "A": "约6000亿元",
            "B": "约5000亿元",
            "C": "约4000亿元",
            "D": "约7000亿元",
        },
        "answer_format": "mcq",
        "gold_answer": "A",
        "expected_evidence_keywords": ["营业收入", "6023", "亿元"],
        "expected_reasoning_patterns": ["营收", "6023"],
    },
    {
        "qid": "regression_fin_002",
        "domain": "financial_reports",
        "question": "公司2025年研发投入占营业收入的比例约为多少？",
        "options": {
            "A": "约3%",
            "B": "约5%",
            "C": "约8%",
            "D": "约12%",
        },
        "answer_format": "mcq",
        "gold_answer": "C",
        "expected_evidence_keywords": ["研发", "485", "6023"],
        "expected_reasoning_patterns": ["研发投入", "占比", "8%"],
    },
    {
        "qid": "regression_fin_003",
        "domain": "financial_reports",
        "question": "公司2025年净利润同比增长情况？",
        "options": {
            "A": "增长超过20%",
            "B": "增长10-20%",
            "C": "增长0-10%",
            "D": "净利润下降",
        },
        "answer_format": "mcq",
        "gold_answer": "B",
        "expected_evidence_keywords": ["净利润", "增长", "同比"],
        "expected_reasoning_patterns": ["净利", "增长"],
    },

    # ======== Regulatory (2 cases) ========
    {
        "qid": "regression_reg_001",
        "domain": "regulatory",
        "question": "根据《证券法》，上市公司应当在每一会计年度结束之日起几个月内报送年度报告？",
        "options": {
            "A": "二个月",
            "B": "三个月",
            "C": "四个月",
            "D": "六个月",
        },
        "answer_format": "mcq",
        "gold_answer": "C",
        "expected_evidence_keywords": ["证券法", "会计年度", "个月", "年度报告"],
        "expected_reasoning_patterns": ["四个月"],
    },
    {
        "qid": "regression_reg_002",
        "domain": "regulatory",
        "question": "以下哪些属于上市公司应当披露的重大事件？（多选）",
        "options": {
            "A": "公司合并、分立",
            "B": "董事长正常退休并公告",
            "C": "重大资产重组",
            "D": "日常采购合同",
        },
        "answer_format": "multi",
        "gold_answer": "AC",
        "expected_evidence_keywords": ["重大事件", "披露", "合并", "资产重组"],
        "expected_reasoning_patterns": ["A.*true", "C.*true"],
    },

    # ======== Insurance (2 cases) ========
    {
        "qid": "regression_ins_001",
        "domain": "insurance",
        "question": "分红保险的红利分配来源包括哪些？（多选）",
        "options": {
            "A": "死差益",
            "B": "利差益",
            "C": "费差益",
            "D": "退保益",
        },
        "answer_format": "multi",
        "gold_answer": "ABC",
        "expected_evidence_keywords": ["分红", "红利", "死差益", "利差益", "费差益"],
        "expected_reasoning_patterns": ["A.*true", "B.*true", "C.*true"],
    },
    {
        "qid": "regression_ins_002",
        "domain": "insurance",
        "question": "保险合同中的免责条款在什么情况下生效？",
        "options": {
            "A": "投保人签字即生效",
            "B": "保险人提示并明确说明后生效",
            "C": "合同成立后自动生效",
            "D": "无需提示，投保人自行阅读",
        },
        "answer_format": "mcq",
        "gold_answer": "B",
        "expected_evidence_keywords": ["免责条款", "提示", "明确说明", "保险法"],
        "expected_reasoning_patterns": ["提示", "说明"],
    },

    # ======== Financial Contracts (2 cases) ========
    {
        "qid": "regression_fc_001",
        "domain": "financial_contracts",
        "question": "借款人发生以下哪些情形时，贷款人有权宣布贷款提前到期？（多选）",
        "options": {
            "A": "未按期支付利息",
            "B": "提供虚假财务信息",
            "C": "擅自改变贷款用途",
            "D": "法定代表人正常变更并通知",
        },
        "answer_format": "multi",
        "gold_answer": "ABC",
        "expected_evidence_keywords": ["违约事件", "利息", "虚假", "用途"],
        "expected_reasoning_patterns": ["A.*true", "B.*true", "C.*true", "D.*false"],
    },
    {
        "qid": "regression_fc_002",
        "domain": "financial_contracts",
        "question": "合同约定担保金额为500万元，担保人最高责任是多少？",
        "options": {
            "A": "不超过500万元",
            "B": "无条件承担全部债务",
            "C": "按债务人偿债能力确定",
            "D": "由法院裁定",
        },
        "answer_format": "mcq",
        "gold_answer": "A",
        "expected_evidence_keywords": ["担保", "500万", "最高", "责任"],
        "expected_reasoning_patterns": ["500万", "不超过"],
    },

    # ======== Research (1 case) ========
    {
        "qid": "regression_res_001",
        "domain": "research",
        "question": "关于2025年中国新能源汽车市场，研究报告预测以下哪项？",
        "options": {
            "A": "渗透率超过50%",
            "B": "销量同比下降",
            "C": "燃油车占比回升",
            "D": "出口量大幅减少",
        },
        "answer_format": "mcq",
        "gold_answer": "A",
        "expected_evidence_keywords": ["新能源", "渗透率", "2025", "预测"],
        "expected_reasoning_patterns": ["新能源", "渗透"],
    },
]


def get_regression_tests() -> list[dict]:
    """Return all regression test cases."""
    return list(REGRESSION_TEST_CASES)


def get_regression_tests_by_domain(domain: str) -> list[dict]:
    """Return regression test cases for a specific domain."""
    return [t for t in REGRESSION_TEST_CASES if t["domain"] == domain]


def run_regression_test(
    pipeline_fn,
    test_cases: list[dict] | None = None,
) -> dict:
    """Run regression tests against a pipeline function.

    Args:
        pipeline_fn: Function that takes a question dict and returns
                     {answer, judgments, reasoning_chain, ...}.
        test_cases: Test cases to run (default: all).

    Returns:
        {total, passed, failed, details: [{qid, passed, reason, ...}]}
    """
    cases = test_cases or REGRESSION_TEST_CASES
    passed = 0
    failed = 0
    details = []

    for tc in cases:
        qid = tc["qid"]
        try:
            result = pipeline_fn(tc)
            answer = result.get("answer", "")
            reasoning = result.get("reasoning_chain", "")

            errors = []

            # Check 1: Answer matches gold
            if answer.upper() != tc["gold_answer"].upper():
                errors.append(f"answer mismatch: got {answer}, expected {tc['gold_answer']}")

            # Check 2: Reasoning contains expected patterns
            for pattern in tc.get("expected_reasoning_patterns", []):
                import re
                if not re.search(pattern, reasoning, re.IGNORECASE):
                    errors.append(f"reasoning missing pattern: {pattern}")

            # Check 3: Confidence should not be 0.3 (fallback sentinel)
            conf = result.get("confidence", 0)
            if conf <= 0.31 and conf >= 0.29:
                errors.append("confidence is fallback value (0.3)")

            if errors:
                failed += 1
                details.append({"qid": qid, "passed": False, "errors": errors})
            else:
                passed += 1
                details.append({"qid": qid, "passed": True})

        except Exception as e:
            failed += 1
            details.append({"qid": qid, "passed": False, "errors": [str(e)]})

    return {
        "total": len(cases),
        "passed": passed,
        "failed": failed,
        "pass_rate": passed / max(len(cases), 1),
        "details": details,
    }
