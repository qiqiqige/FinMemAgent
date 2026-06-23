from __future__ import annotations

"""FinMemAgent Evaluation Framework.

Comprehensive evaluation system for financial QA agent components
and end-to-end performance. Supports per-component benchmarking
and regression testing.

Metrics categories:
  A. Task Success: Accuracy, Domain Accuracy, Format Validity, ECE
  B. Retrieval Quality: Recall@K, Precision@K, MRR, Coverage Ratio
  C. Reasoning Quality: Hallucination Rate, Faithfulness, Self-Check Effectiveness
  D. Efficiency: Tokens/Question, API Calls/Question, Cost Estimate
  E. Confidence: AUROC, Brier Score, Confidence Distribution
"""

# Re-export key functions for convenience
from evaluation.metrics import (
    compute_accuracy,
    compute_domain_accuracy,
    compute_format_validity,
    compute_ece,
    compute_retrieval_recall,
    compute_retrieval_mrr,
    compute_hallucination_rate,
    compute_token_efficiency,
    compute_confidence_auroc,
    compute_brier_score,
    run_full_evaluation,
)

from evaluation.component_bench import (
    ComponentBenchmark,
    run_component_benchmarks,
)

from evaluation.hallucination_detector import (
    HallucinationDetector,
    detect_hallucinations,
)

from evaluation.gold_standard import (
    GoldStandard,
    load_gold_standard,
)

__all__ = [
    # Metrics
    "compute_accuracy",
    "compute_domain_accuracy",
    "compute_format_validity",
    "compute_ece",
    "compute_retrieval_recall",
    "compute_retrieval_mrr",
    "compute_hallucination_rate",
    "compute_token_efficiency",
    "compute_confidence_auroc",
    "compute_brier_score",
    "run_full_evaluation",
    # Benchmarks
    "ComponentBenchmark",
    "run_component_benchmarks",
    # Hallucination
    "HallucinationDetector",
    "detect_hallucinations",
    # Gold Standard
    "GoldStandard",
    "load_gold_standard",
]
