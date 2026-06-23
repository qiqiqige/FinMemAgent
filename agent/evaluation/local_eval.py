from __future__ import annotations

"""Local evaluation — compares predicted answers against gold answers.

Now integrates with the evaluation/ framework for comprehensive metrics
including halluciation detection, confidence calibration, and more.
"""

import csv
import json
from pathlib import Path
from typing import Any


def read_gold_csv(path: str | Path) -> dict[str, str]:
    """Read gold answer CSV. Expects columns: qid, answer."""
    gold: dict[str, str] = {}
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            qid = row.get("qid", "").strip()
            ans = row.get("answer", "").strip().upper()
            if qid and qid != "summary":
                gold[qid] = ans
    return gold


def read_pred_csv(path: str | Path) -> tuple[dict[str, str], int]:
    """Read predicted answer CSV. Returns (answers, total_tokens)."""
    preds: dict[str, str] = {}
    total_tokens = 0
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            qid = row.get("qid", "").strip()
            ans = row.get("answer", "").strip().upper()
            if qid == "summary":
                total_tokens = int(row.get("total_tokens", 0) or 0)
            elif qid:
                preds[qid] = ans
    return preds, total_tokens


def read_evidence_json(path: str | Path) -> dict[str, Any]:
    """Read evidence JSON for advanced evaluation."""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def evaluate_answers(
    gold: dict[str, str],
    preds: dict[str, str],
    total_tokens: int = 0,
    token_budget: int = 5_000_000,
) -> dict[str, Any]:
    """Compute evaluation metrics (backward-compatible).

    Returns dict with accuracy, per-domain breakdown, token score, final score,
    and error list.
    """
    correct = 0
    total = 0
    errors: list[dict[str, str]] = []

    for qid, gold_ans in sorted(gold.items()):
        pred_ans = preds.get(qid, "")
        total += 1
        if pred_ans == gold_ans:
            correct += 1
        else:
            errors.append({
                "qid": qid,
                "gold": gold_ans,
                "pred": pred_ans,
            })

    accuracy = correct / total if total > 0 else 0.0

    # Token score (competition formula)
    token_score = max(0, min(1, (token_budget - total_tokens) / token_budget))
    final_score = 100 * accuracy * (0.7 + 0.3 * token_score)

    return {
        "total": total,
        "correct": correct,
        "accuracy": round(accuracy, 4),
        "total_tokens": total_tokens,
        "token_score": round(token_score, 4),
        "final_score": round(final_score, 2),
        "errors": errors,
    }


def evaluate_answers_comprehensive(
    gold: dict[str, str],
    preds: dict[str, str],
    total_tokens: int = 0,
    token_budget: int = 5_000_000,
    evidence_data: dict[str, Any] | None = None,
    confidences: dict[str, float] | None = None,
    answer_formats: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Compute comprehensive evaluation using the new evaluation/ framework.

    Extends the basic evaluate_answers() with:
    - Domain accuracy breakdown
    - Confidence calibration (ECE, AUROC, Brier Score)
    - Format validity
    - Hallucination detection readiness
    - HTML report generation

    Args:
        gold: {qid: gold_answer}
        preds: {qid: predicted_answer}
        total_tokens: Total tokens used.
        token_budget: Competition token budget.
        evidence_data: Optional evidence.json data for hallucination detection.
        confidences: Optional {qid: confidence} for calibration metrics.
        answer_formats: Optional {qid: format} for format validity check.

    Returns:
        Comprehensive metrics dict.
    """
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

    from evaluation.metrics import (
        compute_accuracy,
        compute_domain_accuracy,
        compute_format_validity,
        compute_ece,
        compute_token_efficiency,
        compute_confidence_auroc,
        compute_brier_score,
        compute_confidence_distribution,
    )

    # Basic accuracy
    acc = compute_accuracy(preds, gold)
    domain_acc = compute_domain_accuracy(preds, gold)

    # Token efficiency
    token_usage = {"_total": {"total": total_tokens}}
    token_eff = compute_token_efficiency(token_usage, token_budget)

    # Competition score
    final_score = 100 * acc["accuracy"] * (0.7 + 0.3 * token_eff["token_score"])

    result: dict[str, Any] = {
        "total": acc["total"],
        "correct": acc["correct"],
        "accuracy": acc["accuracy"],
        "total_tokens": total_tokens,
        "token_score": token_eff["token_score"],
        "final_score": round(final_score, 2),
        "domain_accuracy": domain_acc,
        "errors": acc["errors"],
    }

    # Format validity
    if answer_formats:
        result["format_validity"] = compute_format_validity(preds, answer_formats)

    # Confidence calibration
    if confidences:
        result["ece"] = compute_ece(preds, gold, confidences)
        result["auroc"] = compute_confidence_auroc(preds, gold, confidences)
        result["brier_score"] = compute_brier_score(preds, gold, confidences)
        result["confidence_dist"] = compute_confidence_distribution(confidences)

    # Hallucination readiness
    if evidence_data:
        result["hallucination_ready"] = True
        # Actual detection requires evidence_map from CLI context
        # Call detect_hallucinations() separately with evidence texts

    return result


def evaluate_by_domain(
    gold: dict[str, str],
    preds: dict[str, str],
) -> dict[str, dict[str, Any]]:
    """Compute per-domain accuracy (backward-compatible)."""
    from evaluation.metrics import compute_domain_accuracy, _infer_domains
    domain_map = _infer_domains(list(gold.keys()))
    return compute_domain_accuracy(preds, gold, domain_map)
