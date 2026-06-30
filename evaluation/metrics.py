from __future__ import annotations

"""Core metric computation for the evaluation framework.

All metrics follow industry standards:
- Accuracy metrics: standard NLP evaluation
- Retrieval metrics: IR standard (TREC, MS MARCO)
- Confidence metrics: ML calibration (scikit-learn conventions)
- Hallucination metrics: RAGAS-style NLI verification
"""

import math
from collections import defaultdict
from typing import Any


# ============================================================================
# A. Task Success Metrics
# ============================================================================

def compute_accuracy(
    predictions: dict[str, str],
    gold: dict[str, str],
) -> dict[str, Any]:
    """Compute exact-match accuracy.

    Returns: {accuracy, correct, total, errors: [{qid, gold, pred}]}
    """
    correct = 0
    errors = []
    for qid, gold_ans in gold.items():
        pred_ans = predictions.get(qid, "")
        if pred_ans.upper() == gold_ans.upper():
            correct += 1
        else:
            errors.append({"qid": qid, "gold": gold_ans, "pred": pred_ans})

    total = len(gold)
    return {
        "accuracy": correct / max(total, 1),
        "correct": correct,
        "total": total,
        "errors": errors,
    }


def compute_domain_accuracy(
    predictions: dict[str, str],
    gold: dict[str, str],
    domain_map: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Compute per-domain accuracy breakdown.

    Args:
        domain_map: {qid: domain_name}. Auto-detected from qid prefix if None.

    Returns: {domain_name: {accuracy, correct, total, errors}}
    """
    if domain_map is None:
        domain_map = _infer_domains(list(gold.keys()))

    domains: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"correct": 0, "total": 0, "errors": []}
    )

    for qid, gold_ans in gold.items():
        domain = domain_map.get(qid, "unknown")
        pred_ans = predictions.get(qid, "")
        domains[domain]["total"] += 1
        if pred_ans.upper() == gold_ans.upper():
            domains[domain]["correct"] += 1
        else:
            domains[domain]["errors"].append(
                {"qid": qid, "gold": gold_ans, "pred": pred_ans}
            )

    for domain, stats in domains.items():
        stats["accuracy"] = stats["correct"] / max(stats["total"], 1)

    return dict(domains)


def compute_format_validity(
    predictions: dict[str, str],
    answer_formats: dict[str, str],
) -> dict[str, Any]:
    """Compute fraction of answers with valid format.

    Valid formats:
    - mcq: single letter A-D
    - tf: A or B
    - multi: sorted uppercase letters, no duplicates
    """
    import re
    valid = 0
    invalid_examples = []

    for qid, pred in predictions.items():
        fmt = answer_formats.get(qid, "mcq")
        if fmt == "mcq":
            ok = bool(re.fullmatch(r"[A-D]", pred))
        elif fmt == "tf":
            ok = bool(re.fullmatch(r"[AB]", pred))
        elif fmt == "multi":
            ok = bool(re.fullmatch(r"[A-D]+", pred)) and pred == "".join(sorted(set(pred)))
        else:
            ok = True

        if ok:
            valid += 1
        elif len(invalid_examples) < 10:
            invalid_examples.append({"qid": qid, "pred": pred, "format": fmt})

    total = len(predictions)
    return {
        "format_validity": valid / max(total, 1),
        "valid_count": valid,
        "total": total,
        "invalid_examples": invalid_examples,
    }


def compute_ece(
    predictions: dict[str, str],
    gold: dict[str, str],
    confidences: dict[str, float],
    n_bins: int = 10,
) -> dict[str, Any]:
    """Compute Expected Calibration Error (ECE).

    Bins predictions by confidence, measures gap between
    confidence_bin_avg and accuracy_bin. Lower is better calibrated.

    Reference: Guo et al. (2017) "On Calibration of Modern Neural Networks"
    """
    bin_boundaries = [i / n_bins for i in range(n_bins + 1)]
    bins = [[] for _ in range(n_bins)]

    for qid, gold_ans in gold.items():
        conf = confidences.get(qid, 0.5)
        correct = 1.0 if predictions.get(qid, "").upper() == gold_ans.upper() else 0.0

        bin_idx = min(int(conf * n_bins), n_bins - 1)
        bins[bin_idx].append((conf, correct))

    ece = 0.0
    bin_stats = []
    for i, b in enumerate(bins):
        if not b:
            bin_stats.append({"bin": i, "count": 0, "avg_conf": 0, "accuracy": 0})
            continue
        avg_conf = sum(c for c, _ in b) / len(b)
        accuracy = sum(a for _, a in b) / len(b)
        weight = len(b) / max(len(gold), 1)
        ece += weight * abs(avg_conf - accuracy)
        bin_stats.append({
            "bin": i,
            "count": len(b),
            "avg_conf": round(avg_conf, 4),
            "accuracy": round(accuracy, 4),
        })

    return {"ece": round(ece, 4), "n_bins": n_bins, "bin_stats": bin_stats}


# ============================================================================
# B. Retrieval Quality Metrics
# ============================================================================

def compute_retrieval_recall(
    retrieved_chunks: dict[str, list[str]],  # qid -> list of retrieved chunk_ids
    gold_chunks: dict[str, list[str]],       # qid -> list of gold chunk_ids
    k_values: list[int] = [5, 10, 20],
) -> dict[str, float]:
    """Compute Recall@K for retrieval.

    Recall@K = |retrieved_top_k ∩ gold| / |gold|

    Returns: {f"recall@{k}": score, ...}
    """
    results = {f"recall@{k}": 0.0 for k in k_values}
    total = max(len(gold_chunks), 1)

    for qid, gold_ids in gold_chunks.items():
        retrieved = retrieved_chunks.get(qid, [])
        gold_set = set(gold_ids)

        for k in k_values:
            top_k = set(retrieved[:k])
            if gold_set:
                results[f"recall@{k}"] += len(top_k & gold_set) / len(gold_set)

    for k in k_values:
        results[f"recall@{k}"] = round(results[f"recall@{k}"] / total, 4)

    return results


def compute_retrieval_precision(
    retrieved_chunks: dict[str, list[str]],
    gold_chunks: dict[str, list[str]],
    k_values: list[int] = [5, 10, 20],
) -> dict[str, float]:
    """Compute Precision@K for retrieval.

    Precision@K = |retrieved_top_k ∩ gold| / k
    """
    results = {f"precision@{k}": 0.0 for k in k_values}
    total = max(len(gold_chunks), 1)

    for qid, gold_ids in gold_chunks.items():
        retrieved = retrieved_chunks.get(qid, [])
        gold_set = set(gold_ids)

        for k in k_values:
            top_k = set(retrieved[:k])
            results[f"precision@{k}"] += len(top_k & gold_set) / k

    for k in k_values:
        results[f"precision@{k}"] = round(results[f"precision@{k}"] / total, 4)

    return results


def compute_retrieval_mrr(
    retrieved_chunks: dict[str, list[str]],
    gold_chunks: dict[str, list[str]],
) -> dict[str, float]:
    """Compute Mean Reciprocal Rank.

    MRR = avg(1 / rank_of_first_relevant_chunk)
    """
    total = max(len(gold_chunks), 1)
    mrr_sum = 0.0

    for qid, gold_ids in gold_chunks.items():
        retrieved = retrieved_chunks.get(qid, [])
        gold_set = set(gold_ids)
        for rank, cid in enumerate(retrieved, 1):
            if cid in gold_set:
                mrr_sum += 1.0 / rank
                break

    return {"mrr": round(mrr_sum / total, 4)}


def compute_coverage_ratio(
    evidence_by_option: dict[str, dict[str, list[str]]],  # qid -> {option: chunk_ids}
    options_per_question: dict[str, list[str]],             # qid -> list of option letters
) -> dict[str, float]:
    """Compute fraction of options covered by at least one evidence chunk."""
    total_options = 0
    covered = 0

    for qid, opt_evidence in evidence_by_option.items():
        expected_opts = set(options_per_question.get(qid, []))
        for opt in expected_opts:
            total_options += 1
            if opt_evidence.get(opt):
                covered += 1

    return {"coverage_ratio": round(covered / max(total_options, 1), 4)}


# ============================================================================
# C. Reasoning Quality Metrics (placeholder — requires hallucination detector)
# ============================================================================

def compute_hallucination_rate(
    hallucination_flags: dict[str, list[bool]],  # qid -> [is_hallucination per judgment]
) -> dict[str, Any]:
    """Compute hallucination rate from detector output.

    Returns: {rate, total_judgments, hallucinated_count}
    """
    total = 0
    hallu = 0
    for qid, flags in hallucination_flags.items():
        total += len(flags)
        hallu += sum(1 for f in flags if f)

    return {
        "hallucination_rate": round(hallu / max(total, 1), 4),
        "total_judgments": total,
        "hallucinated_count": hallu,
    }


# ============================================================================
# D. Efficiency Metrics
# ============================================================================

def compute_token_efficiency(
    token_usage: dict[str, dict[str, int]],  # qid -> {prompt, completion, total}
    total_budget: int = 5_000_000,
) -> dict[str, Any]:
    """Compute token efficiency metrics.

    Returns: {total_tokens, avg_per_question, budget_remaining, token_score}
    """
    total = sum(u.get("total", 0) for u in token_usage.values())
    n = max(len(token_usage), 1)

    token_score = max(0.0, min(1.0, (total_budget - total) / total_budget))

    return {
        "total_tokens": total,
        "avg_tokens_per_question": round(total / n, 1),
        "questions_answered": len(token_usage),
        "budget_remaining": total_budget - total,
        "token_score": round(token_score, 4),
    }


# ============================================================================
# E. Confidence Scoring Metrics
# ============================================================================

def compute_confidence_auroc(
    predictions: dict[str, str],
    gold: dict[str, str],
    confidences: dict[str, float],
) -> dict[str, float]:
    """Compute Area Under ROC Curve for confidence vs correctness.

    Higher AUROC = confidence better separates correct from incorrect answers.
    """
    # Build (confidence, is_correct) pairs
    pairs = []
    for qid in gold:
        conf = confidences.get(qid, 0.5)
        correct = 1.0 if predictions.get(qid, "").upper() == gold[qid].upper() else 0.0
        pairs.append((conf, correct))

    if not pairs:
        return {"auroc": 0.5}

    # Simple AUROC computation (no scipy dependency)
    pairs.sort(key=lambda x: x[0], reverse=True)
    n_pos = sum(p[1] for p in pairs)
    n_neg = len(pairs) - n_pos

    if n_pos == 0 or n_neg == 0:
        return {"auroc": 0.5}

    # Count inversions
    tp = 0
    fp = 0
    prev_conf = None
    auc = 0.0

    for conf, correct in pairs:
        if conf != prev_conf:
            auc += (fp / n_neg) * (tp / n_pos)
            prev_conf = conf
        if correct:
            tp += 1
        else:
            fp += 1

    auc += (fp / n_neg) * (tp / n_pos)
    return {"auroc": round(auc, 4)}


def compute_brier_score(
    predictions: dict[str, str],
    gold: dict[str, str],
    confidences: dict[str, float],
) -> dict[str, float]:
    """Compute Brier Score (mean squared error of confidence predictions).

    Lower is better. Range [0, 1].
    """
    total = max(len(gold), 1)
    brier = 0.0

    for qid, gold_ans in gold.items():
        conf = confidences.get(qid, 0.5)
        correct = 1.0 if predictions.get(qid, "").upper() == gold_ans.upper() else 0.0
        brier += (conf - correct) ** 2

    return {"brier_score": round(brier / total, 4)}


def compute_confidence_distribution(
    confidences: dict[str, float],
    n_bins: int = 10,
) -> dict[str, Any]:
    """Compute confidence score distribution histogram."""
    bins = [0] * n_bins
    for conf in confidences.values():
        idx = min(int(conf * n_bins), n_bins - 1)
        bins[idx] += 1

    return {
        "n_bins": n_bins,
        "distribution": bins,
        "mean": round(sum(confidences.values()) / max(len(confidences), 1), 4),
        "min": round(min(confidences.values()) if confidences else 0, 4),
        "max": round(max(confidences.values()) if confidences else 0, 4),
    }


# ============================================================================
# Full Evaluation Runner
# ============================================================================

def run_full_evaluation(
    predictions: dict[str, str],
    gold: dict[str, str],
    answer_formats: dict[str, str] | None = None,
    confidences: dict[str, float] | None = None,
    token_usage: dict[str, dict[str, int]] | None = None,
    retrieved_chunks: dict[str, list[str]] | None = None,
    gold_chunks: dict[str, list[str]] | None = None,
    hallucination_flags: dict[str, list[bool]] | None = None,
    domain_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run the complete evaluation suite and return all metrics.

    This is the main entry point for evaluation.
    """
    results: dict[str, Any] = {}

    # A. Task Success
    acc = compute_accuracy(predictions, gold)
    results["accuracy"] = acc["accuracy"]
    results["correct"] = acc["correct"]
    results["total"] = acc["total"]
    results["errors"] = acc["errors"]

    results["domain_accuracy"] = compute_domain_accuracy(predictions, gold, domain_map)

    if answer_formats:
        results["format_validity"] = compute_format_validity(predictions, answer_formats)

    if confidences:
        results["ece"] = compute_ece(predictions, gold, confidences)

    # B. Retrieval Quality
    if retrieved_chunks and gold_chunks:
        results["retrieval"] = {
            **compute_retrieval_recall(retrieved_chunks, gold_chunks),
            **compute_retrieval_precision(retrieved_chunks, gold_chunks),
            **compute_retrieval_mrr(retrieved_chunks, gold_chunks),
        }

    # C. Reasoning Quality
    if hallucination_flags:
        results["hallucination"] = compute_hallucination_rate(hallucination_flags)

    # D. Efficiency
    if token_usage:
        results["efficiency"] = compute_token_efficiency(token_usage)

    # E. Confidence
    if confidences:
        results["confidence"] = {
            **compute_confidence_auroc(predictions, gold, confidences),
            **compute_brier_score(predictions, gold, confidences),
            **compute_confidence_distribution(confidences),
        }

    # Competition scoring formula
    if token_usage:
        token_score = results["efficiency"]["token_score"]
        results["final_score"] = round(100 * acc["accuracy"] * (0.7 + 0.3 * token_score), 2)

    return results


# ============================================================================
# Helpers
# ============================================================================

def _infer_domains(qids: list[str]) -> dict[str, str]:
    """Infer domain from qid prefix."""
    domain_map = {}
    for qid in qids:
        if qid.startswith("fin_"):
            domain_map[qid] = "financial_reports"
        elif qid.startswith("fc_"):
            domain_map[qid] = "financial_contracts"
        elif qid.startswith("ins_"):
            domain_map[qid] = "insurance"
        elif qid.startswith("reg_"):
            domain_map[qid] = "regulatory"
        elif qid.startswith("res_"):
            domain_map[qid] = "research"
        else:
            domain_map[qid] = "unknown"
    return domain_map
