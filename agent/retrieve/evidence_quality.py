"""证据质量重排与槽位检查模块 — 对检索到的证据片段进行质量评分和筛选。

提供确定性（零LLM token）的证据质量重排序和信息槽位覆盖检查功能。
按文本长度、是否含数字、关键词覆盖等维度进行评分与重排。
"""

from __future__ import annotations

from agent.schemas import RetrievalResult


def rerank_by_quality(
    option_text: str,
    candidates: list[RetrievalResult],
    domain: str = "",
) -> list[RetrievalResult]:
    """对检索候选做确定性质量重排（0 LLM token）。

    按 (score, 文本长度, 是否含数字, domain匹配) 加权重排。
    """
    if not candidates:
        return []

    max_score = max((c.score for c in candidates), default=1.0) or 1.0

    def _key(c: RetrievalResult) -> float:
        text = c.evidence_text or ""
        score = (c.score or 0.0) / max_score
        # 偏好: 有数字的文本 + 适当长度（不要太短/太长）
        has_digit = 0.1 if any(ch.isdigit() for ch in text) else 0.0
        length_bonus = 0.05 if 50 < len(text) < 800 else (-0.05 if len(text) < 20 else 0.0)
        return score + has_digit + length_bonus

    ranked = sorted(candidates, key=_key, reverse=True)
    return ranked


def check_evidence_slots(
    option_text: str,
    evidence: list[RetrievalResult],
    domain: str = "",
) -> dict[str, float]:
    """检查证据覆盖的信息槽位（0 LLM token）。

    返回 dict: slot_name → coverage_score (0.0-1.0)
    """
    if not evidence:
        return {"keyword": 0.0, "numeric": 0.0, "entity": 0.0}

    all_text = " ".join(e.evidence_text or "" for e in evidence)
    slots: dict[str, float] = {}

    # 关键词覆盖
    keywords = [w for w in option_text[:100].split() if len(w) >= 2]
    if keywords:
        hits = sum(1 for kw in keywords if kw in all_text)
        slots["keyword"] = min(1.0, hits / max(1, len(keywords)) * 1.5)
    else:
        slots["keyword"] = 0.5

    # 数值覆盖
    has_digit_option = any(ch.isdigit() for ch in option_text)
    has_digit_evidence = any(ch.isdigit() for ch in all_text)
    slots["numeric"] = 1.0 if has_digit_evidence else (0.3 if has_digit_option else 0.7)

    # 实体覆盖
    slots["entity"] = 0.5  # 默认中等

    return slots
