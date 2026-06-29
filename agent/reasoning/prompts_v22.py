"""V22 Ultra-Compact prompts — 极致压缩版。

V14 baseline: 308K tokens. V22 experimental budget: ~42K (total ≤ 350K).
每条 prompt 必须控制在 ~800-1000 tokens。
"""

from __future__ import annotations

from agent.reasoning.answer_parser import extract_json_object
from agent.reasoning.option_matrix import OptionVerdict
from agent.schemas import Question, RetrievalResult


def _format_ultra_compact(evidence: list[RetrievalResult]) -> str:
    """极致压缩证据格式化：只保留文本+来源，去重。"""
    seen = set()
    lines = []
    for i, e in enumerate(evidence):
        text = (e.evidence_text or "")[:200]  # 截断长文本
        if text.strip() in seen:
            continue
        seen.add(text.strip())
        doc = e.doc_id[:20] if e.doc_id else "?"
        page = e.metadata.get("page", "?") if e.metadata else "?"
        lines.append(f"[{i+1}]({doc}p{page}) {text}")
    return "\n".join(lines[:6])  # max 6 items


def build_ultra_compact_batch_messages(
    question: Question,
    options: dict[str, str],
    shared_evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """超紧凑批量裁决：~800 prompt tokens。"""
    evidence_text = _format_ultra_compact(shared_evidence)
    opts = " | ".join(f"{k}.{v[:80]}" for k, v in sorted(options.items()))

    user = (
        f"题:{question.question[:120]}\n"
        f"选项:{opts}\n"
        f"证据:\n{evidence_text}\n"
        f'输出JSON:{{"A":{{"v":"support|refute|insufficient","c":0.X,"r":"≤20字"}},...}}\n'
        f"规则:support=证据支撑,refute=矛盾,insufficient=不足。答案=support选项连写(如ABD)"
    )
    return [
        {"role": "system", "content": "金融文档核验。只依据证据判断每选项。输出JSON。不编造。"},
        {"role": "user", "content": user},
    ]


def build_ultra_compact_tf_messages(
    question: Question,
    evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """超紧凑TF：~400 prompt tokens。"""
    evidence_text = _format_ultra_compact(evidence)

    user = (
        f"题干:{question.question[:150]}\n"
        f"证据:\n{evidence_text}\n"
        f'输出JSON:{{"a":"A或B","c":0.X,"r":"≤15字"}}\n'
        f"A=正确(证据充分支持) B=错误(证据不足或矛盾)"
    )
    return [
        {"role": "system", "content": "金融文档核验。只依据证据判断对错。输出JSON。不编造。"},
        {"role": "user", "content": user},
    ]


def parse_ultra_compact_batch(text: str) -> dict[str, OptionVerdict]:
    """解析超紧凑批量裁决响应。"""
    obj = extract_json_object(text) or {}
    verdicts: dict[str, OptionVerdict] = {}
    for key in ("A", "B", "C", "D"):
        entry = obj.get(key, {})
        if not isinstance(entry, dict):
            verdicts[key] = OptionVerdict(option=key, verdict=None, confidence=0.0, reason="parse_error", raw_response=text)
            continue
        v = str(entry.get("v", "")).strip().lower()
        verdict = True if v == "support" else (False if v == "refute" else None)
        try:
            conf = max(0.0, min(1.0, float(entry.get("c", 0.0) or 0.0)))
        except (TypeError, ValueError):
            conf = 0.0
        verdicts[key] = OptionVerdict(option=key, verdict=verdict, confidence=conf, reason=str(entry.get("r", "")), raw_response=text)
    return verdicts
