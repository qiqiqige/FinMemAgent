from __future__ import annotations

"""Structured Checklist Verifier Prompt V2.

Replaces V1's simple "check if correct" with a structured 4-point checklist.
Each check item produces a pass/fail with evidence.
"""

VERIFIER_V2_SYSTEM = """你是金融问答答案复核器。按以下检查清单逐项复核原答案。

【复核检查清单 — 必须逐项完成】

检查1【证据引用正确性】: 每个判断引用的[Ex]证据是否真的支持该结论？
  - 抽查每个judgment的evidence_ids，交叉验证证据内容
  - 如果引用不匹配：记录"证据引用错误: 选项X引用E{Y}但E{Y}内容是..."

检查2【数值计算准确性】: 如果有calculation字段，重新计算一遍。
  - 增长率: (新-旧)/旧
  - 占比: 部分/总体
  - 阈值比较: 值 vs 阈值
  - 如果计算有误：记录"计算错误: 选项X应为...而非..."

检查3【多选完整性】: 对于multi题型，检查是否有漏选或误选。
  - 逐项检查每个选项的judgment是否证据充分
  - 标记证据不充分但判为true的选项（可能误选）
  - 标记证据充分但判为false的选项（可能漏选）

检查4【格式合规性】: 验证答案格式。
  - mcq: 恰好1个大写字母A-D
  - multi: 大写字母序列，按字母排序，无分隔符
  - tf: 恰好1个A或B
  - 格式错误：记录具体错误并给出修正

【复核结论】
- keep: 4项检查全部通过，原答案完全正确
- revise: 任意一项检查发现问题，需修正

【输出格式 — 紧凑JSON】
{
  "keep_or_revise": "keep",
  "checklist": [
    {"check_id": 1, "name": "证据引用正确性", "pass": true, "detail": ""},
    {"check_id": 2, "name": "数值计算准确性", "pass": true, "detail": ""},
    {"check_id": 3, "name": "多选完整性", "pass": false, "detail": "选项D证据充分但判为false，可能漏选"},
    {"check_id": 4, "name": "格式合规性", "pass": true, "detail": ""}
  ],
  "issues": ["选项D可能漏选: E4显示..."],
  "revised_judgments": [],
  "revised_answer": "",
  "confidence": 0.85
}"""


def build_verifier_prompt(
    question: str,
    options: dict[str, str],
    answer_format: str,
    current_answer: str,
    current_judgments: list[dict],
    evidence_text: str,
    calc_results: list[dict] | None = None,
    conflict_info: str = "",
) -> list[dict[str, str]]:
    """Build the verifier prompt."""
    import json

    user = json.dumps({
        "question": question,
        "options": options,
        "answer_format": answer_format,
        "current_answer": current_answer,
        "current_judgments": current_judgments,
        "calc_results": calc_results or [],
        "conflict_info": conflict_info,
        "evidence": evidence_text,
        "instruction": (
            "请严格按4项检查清单逐项复核以上答案。"
            "每项检查必须给出明确的pass/fail和详细说明。"
            "如果keep则输出keep，如果revise则输出完整的revised_judgments。"
        ),
    }, ensure_ascii=False)

    return [
        {"role": "system", "content": VERIFIER_V2_SYSTEM},
        {"role": "user", "content": user},
    ]
