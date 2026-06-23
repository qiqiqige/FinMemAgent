from __future__ import annotations

"""Cross-Document Verifier V2 — structured 4-point checklist verification.

Step 3 of the ISR chain. Uses a structured checklist approach:
1. Evidence citation correctness
2. Numerical calculation accuracy
3. Multi-select completeness
4. Format compliance
"""

import json
from typing import Any

from agent.schemas import QuestionRecord, VerdictResult


def verify(
    q: QuestionRecord,
    previous_judgments: list[dict[str, Any]],
    evidence_text: str,
    qwen_client: Any,
    calc_results: list[dict[str, Any]] | None = None,
    conflict_text: str = "",
) -> VerdictResult:
    """Run structured checklist verification.

    Args:
        q: The question record.
        previous_judgments: Judgments from option_judge_batch.
        evidence_text: The formatted evidence text.
        qwen_client: Qwen client for the verifier call.
        calc_results: Optional domain calculator results.
        conflict_text: Optional conflict ledger text.

    Returns:
        VerdictResult with keep_or_revise, issues, and revised results.
    """
    if not qwen_client.available():
        return VerdictResult(keep_or_revise="keep", confidence=0.5)

    from agent.reasoning.prompts.verifier_v2 import build_verifier_prompt

    current_answer = _determine_answer(previous_judgments, q.answer_format)
    messages = build_verifier_prompt(
        question=q.question,
        options=q.options,
        answer_format=q.answer_format,
        current_answer=current_answer,
        current_judgments=previous_judgments,
        evidence_text=evidence_text,
        calc_results=calc_results or [],
        conflict_info=conflict_text,
    )

    try:
        data = qwen_client.chat_json_for_stage(
            messages, stage="verify", difficulty="medium",
            max_tokens=2048,
        )

        keep_or_revise = data.get("keep_or_revise", "keep")
        issues = data.get("issues", [])
        checklist = data.get("checklist", [])
        confidence = float(data.get("confidence", 0.7))

        revised_judgments = data.get("revised_judgments", [])
        revised_answer = data.get("revised_answer", "")

        if not revised_answer and revised_judgments:
            revised_answer = _determine_answer(revised_judgments, q.answer_format)

        return VerdictResult(
            keep_or_revise=keep_or_revise,
            revised_answer=revised_answer or current_answer,
            revised_judgments=revised_judgments,
            issues=issues,
            confidence=confidence,
        )

    except Exception as e:
        return VerdictResult(
            keep_or_revise="keep",
            issues=[f"Verifier error: {str(e)[:80]}"],
            confidence=0.5,
        )


def _determine_answer(
    judgments: list[dict[str, Any]], answer_format: str,
) -> str:
    """Determine answer string from option judgments."""
    if not judgments:
        return "A"
    if answer_format == "multi":
        true_opts = sorted([
            j.get("option", "") for j in judgments
            if j.get("verdict") == "true"
        ])
        return "".join(true_opts) if true_opts else "A"
    else:
        true_j = [j for j in judgments if j.get("verdict") == "true"]
        if true_j:
            best = max(true_j, key=lambda j: j.get("confidence", 0))
        else:
            best = max(judgments, key=lambda j: j.get("confidence", 0))
        return best.get("option", "A")
