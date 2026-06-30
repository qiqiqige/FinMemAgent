from __future__ import annotations

"""Per-component benchmarking harness.

Evaluates each pipeline component in isolation with controlled inputs
to identify bottlenecks and regression issues.
"""

import time
from typing import Any, Callable


class ComponentBenchmark:
    """Run isolated benchmarks on each pipeline component.

    Usage:
        bench = ComponentBenchmark()
        bench.evaluate_retrieval(retriever, questions, gold_chunks)
        bench.evaluate_option_judge(judge_fn, questions, evidence, gold_answers)
        report = bench.summary()
    """

    def __init__(self):
        self._results: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------
    # Retrieval evaluation
    # ------------------------------------------------------------------

    def evaluate_retrieval(
        self,
        retrieve_fn: Callable,
        questions: list[dict[str, Any]],
        gold_chunks: dict[str, list[str]],
        top_k: int = 12,
    ) -> dict[str, Any]:
        """Evaluate retrieval in isolation.

        Args:
            retrieve_fn: Function that takes a question dict and returns
                         {merged: [{chunk_id, ...}], evidence_by_option: {...}}.
            questions: List of question dicts.
            gold_chunks: {qid: [gold_chunk_ids]}.
            top_k: Top-K for recall computation.

        Returns:
            Dict with recall@k, precision@k, MRR, latency stats.
        """
        from evaluation.metrics import (
            compute_retrieval_recall,
            compute_retrieval_precision,
            compute_retrieval_mrr,
        )

        retrieved: dict[str, list[str]] = {}
        latencies: list[float] = []

        for q in questions:
            qid = q.get("qid", "")
            t0 = time.time()
            try:
                result = retrieve_fn(q)
                chunks = result.get("merged", [])
                retrieved[qid] = [c.get("chunk_id", "") for c in chunks[:top_k]]
            except Exception as e:
                retrieved[qid] = []
                print(f"  retrieval error for {qid}: {e}")
            latencies.append(time.time() - t0)

        metrics = {
            **compute_retrieval_recall(retrieved, gold_chunks),
            **compute_retrieval_precision(retrieved, gold_chunks),
            **compute_retrieval_mrr(retrieved, gold_chunks),
            "avg_latency_ms": round(sum(latencies) / max(len(latencies), 1) * 1000, 1),
            "total_questions": len(questions),
        }

        self._results["retrieval"] = metrics
        return metrics

    # ------------------------------------------------------------------
    # Option Judge evaluation
    # ------------------------------------------------------------------

    def evaluate_option_judge(
        self,
        judge_fn: Callable,
        questions: list[dict[str, Any]],
        evidence_map: dict[str, str],  # qid -> evidence_text
        gold_answers: dict[str, str],
        gold_judgments: dict[str, list[dict[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        """Evaluate option judging in isolation.

        Args:
            judge_fn: Function that takes (question_dict, evidence_text) and
                      returns {answer, confidence, judgments, reasoning_chain, ...}.
            questions: List of question dicts.
            evidence_map: {qid: evidence_text} — pre-retrieved evidence.
            gold_answers: {qid: correct_answer}.
            gold_judgments: Optional {qid: [per-option gold judgments]}.

        Returns:
            Metrics on judging accuracy, confidence calibration, latency.
        """
        from evaluation.metrics import compute_accuracy, compute_ece

        predictions: dict[str, str] = {}
        confidences: dict[str, float] = {}
        latencies: list[float] = []
        format_errors = 0

        for q in questions:
            qid = q.get("qid", "")
            evidence = evidence_map.get(qid, "")
            if not evidence:
                predictions[qid] = "A"
                confidences[qid] = 0.3
                continue

            t0 = time.time()
            try:
                result = judge_fn(q, evidence)
                predictions[qid] = result.get("answer", "A")
                confidences[qid] = result.get("confidence", 0.5)
                if result.get("mode") == "fallback":
                    format_errors += 1
            except Exception as e:
                predictions[qid] = "A"
                confidences[qid] = 0.3
                format_errors += 1
                print(f"  judge error for {qid}: {e}")
            latencies.append(time.time() - t0)

        accuracy = compute_accuracy(predictions, gold_answers)
        ece = compute_ece(predictions, gold_answers, confidences)

        metrics = {
            "accuracy": accuracy["accuracy"],
            "correct": accuracy["correct"],
            "total": accuracy["total"],
            "ece": ece["ece"],
            "format_errors": format_errors,
            "avg_latency_ms": round(sum(latencies) / max(len(latencies), 1) * 1000, 1),
            "errors": accuracy["errors"][:10],
        }

        self._results["option_judge"] = metrics
        return metrics

    # ------------------------------------------------------------------
    # Verifier evaluation
    # ------------------------------------------------------------------

    def evaluate_verifier(
        self,
        verify_fn: Callable,
        questions: list[dict[str, Any]],
        pre_verification_results: list[dict[str, Any]],
        gold_answers: dict[str, str],
    ) -> dict[str, Any]:
        """Evaluate verifier: does it catch errors? Does it introduce errors?

        Returns:
            {correction_rate, over_correction_rate, net_improvement, ...}
        """
        corrections = 0
        over_corrections = 0
        correct_before = 0
        correct_after = 0
        total = 0

        for q, pre_result in zip(questions, pre_verification_results):
            qid = q.get("qid", "")
            gold = gold_answers.get(qid, "")
            pre_answer = pre_result.get("answer", "")

            total += 1
            if pre_answer.upper() == gold.upper():
                correct_before += 1

            try:
                post_result = verify_fn(q, pre_result)
                post_answer = post_result.get("revised_answer", pre_answer)
            except Exception:
                post_answer = pre_answer

            if post_answer.upper() == gold.upper():
                correct_after += 1
                if pre_answer.upper() != gold.upper():
                    corrections += 1
            else:
                if pre_answer.upper() == gold.upper():
                    over_corrections += 1

        metrics = {
            "accuracy_before": round(correct_before / max(total, 1), 4),
            "accuracy_after": round(correct_after / max(total, 1), 4),
            "net_improvement": round((correct_after - correct_before) / max(total, 1), 4),
            "correction_rate": round(corrections / max(total, 1), 4),
            "over_correction_rate": round(over_corrections / max(total, 1), 4),
            "total": total,
        }

        self._results["verifier"] = metrics
        return metrics

    # ------------------------------------------------------------------
    # Self-Check evaluation
    # ------------------------------------------------------------------

    def evaluate_self_check(
        self,
        self_check_fn: Callable,
        questions: list[dict[str, Any]],
        pre_check_results: list[dict[str, Any]],
        gold_answers: dict[str, str],
    ) -> dict[str, Any]:
        """Evaluate self-check: does it improve answers?

        Returns:
            {correction_rate, over_correction_rate, net_improvement, change_log_stats}
        """
        corrections = 0
        over_corrections = 0
        correct_before = 0
        correct_after = 0
        total_changes = 0
        total = 0

        for q, pre_result in zip(questions, pre_check_results):
            qid = q.get("qid", "")
            gold = gold_answers.get(qid, "")
            pre_answer = pre_result.get("answer", "")

            total += 1
            if pre_answer.upper() == gold.upper():
                correct_before += 1

            try:
                post_result = self_check_fn(q, pre_result)
                post_answer = post_result.get("answer", pre_answer)
            except Exception:
                post_answer = pre_answer

            if post_answer.upper() == gold.upper():
                correct_after += 1
                if pre_answer.upper() != gold.upper():
                    corrections += 1
            else:
                if pre_answer.upper() == gold.upper():
                    over_corrections += 1

            if post_answer != pre_answer:
                total_changes += 1

        metrics = {
            "accuracy_before": round(correct_before / max(total, 1), 4),
            "accuracy_after": round(correct_after / max(total, 1), 4),
            "net_improvement": round((correct_after - correct_before) / max(total, 1), 4),
            "correction_rate": round(corrections / max(total, 1), 4),
            "over_correction_rate": round(over_corrections / max(total, 1), 4),
            "change_rate": round(total_changes / max(total, 1), 4),
            "total": total,
        }

        self._results["self_check"] = metrics
        return metrics

    # ------------------------------------------------------------------
    # End-to-end evaluation
    # ------------------------------------------------------------------

    def evaluate_end_to_end(
        self,
        pipeline_fn: Callable,
        questions: list[dict[str, Any]],
        gold_answers: dict[str, str],
        token_budget: int = 5_000_000,
    ) -> dict[str, Any]:
        """Full end-to-end pipeline evaluation.

        Args:
            pipeline_fn: Function that takes a list of question dicts and returns
                         {results: [{qid, answer, confidence, ...}], total_tokens, ...}.
        """
        t0 = time.time()
        try:
            output = pipeline_fn(questions)
        except Exception as e:
            return {"error": str(e), "total_questions": len(questions)}

        results_list = output.get("results", [])
        total_tokens = output.get("total_tokens", 0)
        elapsed = time.time() - t0

        predictions = {r["qid"]: r["answer"] for r in results_list}
        confidences = {r["qid"]: r.get("confidence", 0.5) for r in results_list}

        from evaluation.metrics import (
            compute_accuracy,
            compute_ece,
            compute_token_efficiency,
        )

        accuracy = compute_accuracy(predictions, gold_answers)
        ece = compute_ece(predictions, gold_answers, confidences)
        token_eff = compute_token_efficiency(
            {r["qid"]: {"total": r.get("total_tokens", 0)} for r in results_list},
            total_budget=token_budget,
        )

        metrics = {
            "accuracy": accuracy["accuracy"],
            "correct": accuracy["correct"],
            "total": accuracy["total"],
            "ece": ece["ece"],
            **token_eff,
            "total_time_s": round(elapsed, 1),
            "tokens_per_second": round(total_tokens / max(elapsed, 1), 1),
            "errors": accuracy["errors"][:10],
        }

        self._results["end_to_end"] = metrics
        return metrics

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        """Get a summary of all benchmark results."""
        return dict(self._results)

    def print_summary(self) -> None:
        """Print a formatted summary table."""
        print("\n" + "=" * 60)
        print("Component Benchmark Summary")
        print("=" * 60)
        for component, metrics in self._results.items():
            print(f"\n--- {component} ---")
            for key, value in metrics.items():
                if isinstance(value, float):
                    print(f"  {key}: {value:.4f}")
                else:
                    print(f"  {key}: {value}")


def run_component_benchmarks(
    retriever=None,
    judge_fn=None,
    verifier_fn=None,
    self_check_fn=None,
    pipeline_fn=None,
    questions=None,
    gold_answers=None,
    gold_chunks=None,
    evidence_map=None,
) -> ComponentBenchmark:
    """Run all available component benchmarks.

    Returns a ComponentBenchmark with results populated.
    """
    bench = ComponentBenchmark()

    if retriever and questions and gold_chunks:
        print("Benchmarking retrieval...")
        bench.evaluate_retrieval(retriever.retrieve_for_question, questions, gold_chunks)

    if judge_fn and questions and evidence_map and gold_answers:
        print("Benchmarking option judge...")
        bench.evaluate_option_judge(judge_fn, questions, evidence_map, gold_answers)

    if verifier_fn and questions and gold_answers:
        print("Benchmarking verifier (requires pre-verification results)...")
        # Would need pre_verification_results — skip if not available

    if pipeline_fn and questions and gold_answers:
        print("Benchmarking end-to-end pipeline...")
        bench.evaluate_end_to_end(pipeline_fn, questions, gold_answers)

    bench.print_summary()
    return bench
