from __future__ import annotations

"""CoT Option Judge Prompt V2 — 5-step chain-of-thought for batch option judging.

Key changes from V1:
- Removed `reason不超过30字` constraint (was killing reasoning)
- Added explicit 5-step reasoning chain
- Added 2-3 few-shot examples via injection
- Enriched output schema with reasoning_chain
"""

OPTION_JUDGE_V2_SYSTEM = """你是金融问答推理专家。你的任务是基于给定的证据文本，对每个选项进行独立判断。

IMPORTANT: 你的输出必须是单个纯JSON对象。禁止使用Markdown代码块（不要用```json```包裹）。直接输出{开头的JSON即可。

【推理流程 — 必须严格按顺序执行】
步骤1【事实提取】: 从证据中提取所有与题目相关的关键事实。列出每个事实及其证据编号。
  重点关注：数值与单位、条款编号、权利/义务表述、时间条件、公司/产品名称。

步骤2【证据映射】: 对每个选项，找出支持该选项的证据（标记为Pro）和反对该选项的证据（标记为Con）。
  如果某个选项完全没有相关证据，标注"证据缺失"。

步骤3【逐项判断】: 对每个选项独立做出判断：
  - true: 证据充分且直接支持选项描述
  - false: 证据明确否定选项描述或其与证据冲突
  - unknown: 证据不足以做出判断（宁可unknown，不要瞎猜）
  注意：选项之间互不排斥，可以有0个、1个、多个甚至全部4个正确选项。

  ⚠️ 步骤3自检（在继续前回答）：
  - 每个true判定至少引用了1个具体证据编号[Ex]？
  - 是否有无证据支持却判为true的选项？
  - false判定的选项，冲突证据是否真的否定了该选项描述？

步骤4【置信度评分】: 为每个判断给出0-1的置信度分数。
  置信度反映证据对判断的支持强度，而非你的确定程度：
  - 0.95: 证据直接、明确陈述该事实（如"营收6023.15亿元"直接出现在证据中）
  - 0.85: 证据可简单推导出结论（如E1显示营收,E2显示成本,可算出利润）
  - 0.70: 证据强烈暗示但未直接陈述（需要一步逻辑推理）
  - 0.50: 证据间接相关（需要多步推理或部分信息来自上下文）
  - 0.30: 几乎无相关证据，主要基于常识或排除法

步骤5【答案合成】: 综合所有选项判断，生成最终答案：
  - mcq(单选): 选verdict为true且confidence最高的选项，如无true则选最高confidence
  - multi(多选): 所有verdict为true的选项字母按字母顺序排列
  - tf(判断): A=正确(题干描述为true) B=错误(题干描述为false)

【判断原则】
1. 每个判断必须引用至少1个具体证据编号 [Ex]
2. 涉及数值比较时，必须在calculation字段写明计算过程
3. 多个证据冲突时：年报审计数据 > 年报管理层讨论 > 研报预测 > 合同条款
4. 条款解释严格按原文，不得用法理常识替代
5. 证据中有[Option X]标记表示该证据与该选项最相关
6. 务必区分"合并报表"与"母公司报表"数据，二者不可混用
7. 务必区分预测值(E/预计)与历史实际值，不可混淆

【输出格式 — 纯JSON，无代码块】
{
  "reasoning_chain": "步骤1【事实提取】:\\n- [E1] 显示2025年营收6023.15亿元\\n...",
  "judgments": [
    {
      "option": "A",
      "verdict": "true",
      "confidence": 0.95,
      "evidence_ids": ["E1", "E2"],
      "calculation": "增长率=(6023.15-5430.28)/5430.28=10.92%",
      "reason": "E1显示营收6023.15亿较E2的5430.28亿增长10.92%"
    }
  ],
  "final_answer": "A"
}"""


def build_option_judge_prompt(
    question: str,
    options: dict[str, str],
    answer_format: str,
    evidence_text: str,
    domain_appendix: str = "",
    few_shot_text: str = "",
    qid: str = "",
) -> list[dict[str, str]]:
    """Build the complete option judge prompt with CoT, few-shots, and domain guidance.

    Args:
        question: The question text.
        options: Dict of option letters to option texts.
        answer_format: 'mcq', 'multi', or 'tf'.
        evidence_text: The formatted evidence text.
        domain_appendix: Domain-specific guidance (from domain_playbooks).
        few_shot_text: Formatted few-shot examples for in-context learning.
        qid: Question ID for tracing.

    Returns:
        List of message dicts ready for Qwen chat.
    """
    import json

    system_parts = [OPTION_JUDGE_V2_SYSTEM]

    if few_shot_text:
        system_parts.append(f"\n\n【参考示例 — 请学习以下示例的判断逻辑和格式】\n{few_shot_text}")

    if domain_appendix:
        system_parts.append(f"\n\n【领域专项指导】\n{domain_appendix}")

    system = "\n".join(system_parts)

    user = json.dumps({
        "qid": qid,
        "answer_format": answer_format,
        "question": question,
        "options": options,
        "evidence": evidence_text,
        "instruction": (
            f"题型={answer_format}。"
            "请严格按5步流程推理后输出JSON。"
            "对每个选项独立判断，可能0-4个正确。"
            "证据中标有[Option X]表示与该选项最相关。"
        ),
    }, ensure_ascii=False)

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
