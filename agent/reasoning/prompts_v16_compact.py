"""V16 compact judge prompts — ~30% fewer tokens than V15 equivalents.

Key compressions vs V15's build_option_evidence_judgement_messages:
- Shorter system prompt (~150 chars vs ~500)
- Evidence formatted without doc_id/title/page/clause metadata
- Output: pure JSON with fixed compact schema
- Max reason length: 40 chars (vs 60)
- Evidence cap: 5 items (vs 8)
"""

from __future__ import annotations

from agent.reasoning.prompts import DOMAIN_ROLES
from agent.schemas import Question, RetrievalResult


def format_evidence_compact(evidence: list[RetrievalResult], max_items: int = 5) -> str:
    """Format evidence for compact prompt — chunk_id + text only, no metadata.

    Saves ~30% of evidence formatting chars vs the full format_evidence()
    which includes doc_id, page, title, clause for each chunk.
    """
    if not evidence:
        return "无证据。"

    items = evidence[:max_items]
    lines: list[str] = []
    for idx, item in enumerate(items, start=1):
        text = (item.evidence_text or "").strip()
        if not text:
            continue
        lines.append(f"[{idx}] {text}")
    return "\n\n".join(lines) if lines else "无证据。"


def build_compact_judge_messages(
    question: Question,
    option_key: str,
    option_text: str,
    evidence: list[RetrievalResult],
) -> list[dict[str, str]]:
    """Build compact judge messages for a single option.

    ~30% token reduction vs build_option_evidence_judgement_messages
    achieved through:
    1. Shorter system prompt (150 chars)
    2. Compact evidence formatting (no metadata per chunk)
    3. Pure JSON output with fixed schema
    4. Shorter reason limit
    """
    role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答专家。")
    evidence_text = format_evidence_compact(evidence, max_items=5)

    user = f"""判断选项 {option_key}: {option_text}

题干: {question.question}

证据:
{evidence_text}

输出JSON(勿带markdown):
{{"relation":"support|refute|insufficient","confidence":0.0-1.0,"reason":"≤40字理由"}}

规则: support=证据支持选项 refute=证据否定选项 insufficient=证据不足 不得用外部知识"""
    return [
        {"role": "system", "content": f"{role} 仅依据证据判定选项。不得使用外部知识。"},
        {"role": "user", "content": user},
    ]
