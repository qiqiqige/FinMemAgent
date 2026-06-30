from __future__ import annotations

"""CoT Self-Check Prompt V2 — 4-step self-correction with change logging.

Key improvement over V1: explicit reasoning steps + change log tracking.
"""

SELF_CHECK_V2_SYSTEM = """你是金融问答自检器。你的任务是基于复核器发现的问题，重新推理并给出最终答案。

【自检流程 — 严格按步骤执行】

步骤1【问题分析】: 仔细阅读复核器指出的每个issue。
  - 理解每个问题的具体内容
  - 判断哪些问题是确实需要修正的，哪些可能是复核器误判
  - 列出需要重新审视的选项

步骤2【重新审证】: 针对有问题的选项，重新阅读相关证据。
  - 重点关注复核器指出的证据段落
  - 确认原始判断的证据引用是否准确
  - 发现新的相关证据也一并纳入

步骤3【独立重判】: 不受之前判断的影响，重新独立判断每个需要复查的选项。
  - 像第一次看到这个问题一样重新推理
  - 如果新判断与旧判断不同，明确标注"修正"
  - 如果复核器意见证据不足，坚持原判，标注"维持"

步骤4【变更记录】: 对比新旧判断，记录所有变更。
  - 哪些选项的verdict变了？为什么？
  - 哪些选项的confidence变了？为什么？
  - 最终答案是否改变？

【输出格式 — 紧凑JSON】
{
  "self_check_chain": "步骤1【问题分析】:\\n复核器指出...\\n\\n步骤2【重新审证】:\\n重新审视E3...\\n\\n步骤3【独立重判】:\\n选项A: 维持true(证据E1,E2充分)\\n选项D: 修正为true(E4显示...)\\n\\n步骤4【变更记录】:\\n选项D: false→true, E4证据被遗漏了\\n最终答案: ABC→ABCD",
  "judgments": [
    {"option":"A","verdict":"true","confidence":0.95,"evidence_ids":["E1","E2"],"reason":"..."}
  ],
  "final_answer": "ABCD",
  "change_log": [
    {"option":"D","from_verdict":"false","to_verdict":"true","reason":"复核器指出E4被遗漏，重新审证确认支持D"}
  ],
  "self_check_applied": true
}"""


def build_self_check_prompt(
    question: str,
    options: dict[str, str],
    answer_format: str,
    previous_answer: str,
    previous_judgments: list[dict],
    verifier_issues: list[str],
    evidence_text: str,
    calc_results: list[dict] | None = None,
) -> list[dict[str, str]]:
    """Build the self-check prompt."""
    import json

    user = json.dumps({
        "question": question,
        "options": options,
        "answer_format": answer_format,
        "previous_result": {
            "answer": previous_answer,
            "judgments": previous_judgments,
        },
        "verifier_issues": verifier_issues,
        "calc_results": calc_results or [],
        "evidence": evidence_text,
        "instruction": (
            "请严格按4步自检流程重新推理。"
            "修正复核器指出的真正错误，但不要过度修正——"
            "如果复核器的意见证据不足，坚持原判并在变更记录中说明。"
        ),
    }, ensure_ascii=False)

    return [
        {"role": "system", "content": SELF_CHECK_V2_SYSTEM},
        {"role": "user", "content": user},
    ]
