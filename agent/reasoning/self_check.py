from __future__ import annotations

"""Self-Check V2 — 4-step CoT self-correction with change logging.

Step 4 of the ISR chain. When the verifier detects issues or confidence
is below threshold, re-evaluates with the verifier's feedback.

Key improvement: explicit 4-step CoT with change_log tracking.
"""

import json
from typing import Any

from agent.schemas import QuestionRecord


def self_check(
    q: QuestionRecord,
    previous_result: dict[str, Any],
    verifier_issues: list[str],
    evidence_text: str,
    qwen_client: Any,
    calc_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run 4-step CoT self-check correction.

    Args:
        q: The question record.
        previous_result: Result from option_judge_batch.
        verifier_issues: Issues found by the verifier.
        evidence_text: The formatted evidence text.
        qwen_client: Qwen client.
        calc_results: Optional calculator results.

    Returns:
        Corrected result dict with judgments, answer, and change_log.
    """
    if not qwen_client.available():
        return previous_result

    from agent.reasoning.prompts.self_check_v2 import build_self_check_prompt

    previous_answer = previous_result.get("answer", "")
    previous_judgments = previous_result.get("judgments", [])

    messages = build_self_check_prompt(
        question=q.question,
        options=q.options,
        answer_format=q.answer_format,
        previous_answer=previous_answer,
        previous_judgments=previous_judgments,
        verifier_issues=verifier_issues,
        evidence_text=evidence_text,
        calc_results=calc_results,
    )

    try:
        data = qwen_client.chat_json_for_stage(
            messages, stage="self_check", difficulty="medium",
            max_tokens=2048,
        )

        from agent.reasoning.answer_normalizer import normalize_answer

        raw_answer = data.get("final_answer", previous_answer)
        answer = normalize_answer(
            str(raw_answer), q.answer_format,
            fallback=previous_answer,
        )

        judgments = data.get("judgments", previous_judgments)
        change_log = data.get("change_log", [])

        # Update working memory with changes
        if change_log:
            try:
                from agent.memory.working_memory import WorkingMemory
                # Changes are logged in the result for CLI to pick up
            except ImportError:
                pass

        min_conf = min(
            (j.get("confidence", 0.5) for j in judgments),
            default=0.5,
        )

        return {
            "qid": q.qid,
            "answer": answer,
            "mode": "qwen_self_checked",
            "judgments": judgments,
            "confidence": min_conf,
            "self_check_applied": True,
            "change_log": change_log,
            "self_check_chain": data.get("self_check_chain", ""),
            "_usage": data.get("_usage", {}),
        }

    except Exception:
        return {**previous_result, "self_check_failed": True}
