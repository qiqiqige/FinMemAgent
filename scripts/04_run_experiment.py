"""04 — V15 Shared Experiment Runner.

Dispatches A-board questions to experimental solvers (ev-depth, cross-verify,
chain-reason). Each experiment reuses the same retrieval, compression, and LLM
infrastructure but implements a different reasoning strategy.

Solvers are loaded via importlib.import_module() so they can be built
independently in Tasks 3-5 without blocking the shared runner.

Usage:
    python scripts/04_run_experiment.py --experiment ev-depth --limit 5
    python scripts/04_run_experiment.py --experiment cross-verify --domains financial_reports
    python scripts/04_run_experiment.py --experiment chain-reason --resume
    python scripts/04_run_experiment.py --help
"""

from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.compress.rule_filter import RuleEvidenceCompressor
from agent.config import Settings
from agent.data.questions import load_questions
from agent.index.bm25 import BM25SearchIndex
from agent.index.document_index import DocumentSearchIndex
from agent.io.jsonl import read_jsonl, write_jsonl
from agent.llm.qwen_client import QwenClient
from agent.retrieve.retriever import Retriever
from agent.runtime.logicrag_config import load_logicrag_runtime_config
from agent.runtime.parallel import parallel_map_ordered
from agent.schemas import AnswerResult, Question, TokenUsage

# ---------------------------------------------------------------------------
# Experiment registry — maps experiment keys to solver module paths and class
# names. Solvers are loaded lazily via importlib so Tasks 3-5 can build them
# independently without blocking the shared runner.
# ---------------------------------------------------------------------------
EXPERIMENT_SOLVERS: dict[str, dict[str, str]] = {
    "ev-depth": {
        "module": "agent.reasoning.solver_ev_depth",
        "class": "EvidenceDepthSolver",
    },
    "cross-verify": {
        "module": "agent.reasoning.solver_cross_verify",
        "class": "CrossVerifySolver",
    },
    "chain-reason": {
        "module": "agent.reasoning.solver_chain_reason",
        "class": "ChainReasonSolver",
    },
    # ---- Phase 2: Scheme C ----
    "exhaustive-retrieval": {
        "module": "agent.reasoning.solver_exhaustive_retrieval",
        "class": "ExhaustiveRetrievalSolver",
    },
    # ---- Phase 3: Scheme B ----
    "conditional-cross-verify": {
        "module": "agent.reasoning.solver_conditional_cross_verify",
        "class": "ConditionalCrossVerifySolver",
    },
    # ---- Phase 4: Scheme A ----
    "dual-query": {
        "module": "agent.reasoning.solver_dual_query",
        "class": "DualQuerySolver",
    },
    # ---- Phase 5: V14 Enhanced (wrapper + conditional cross-verify) ----
    "v14-enhanced": {
        "module": "agent.reasoning.solver_v14_enhanced",
        "class": "V14EnhancedSolver",
    },
    # ---- Phase 6: V15 Evidence-Centric (better evidence, single judge) ----
    "v15-evidence": {
        "module": "agent.reasoning.solver_v15_evidence",
        "class": "V15EvidenceSolver",
    },
    # ---- V16 Combined ----
    "v16-combined": {
        "module": "agent.reasoning.solver_v16_combined",
        "class": "V16CombinedSolver",
    },
    # ---- V17 ----
    "v17": {
        "module": "agent.reasoning.solver_v17",
        "class": "V17Solver",
    },
    # ---- V18 Token-Optimized ----
    "v18": {
        "module": "agent.reasoning.solver_v18",
        "class": "V18TokenOptimizedSolver",
    },
    # ---- V22 Batch Judge (token-optimized v2) ----
    "v22-batch": {
        "module": "agent.reasoning.solver_v22_batch",
        "class": "V22BatchSolver",
    },
    # ---- V19 Multi-Dimension Fusion ----
    "v19-evidence-deep": {
        "module": "agent.reasoning.solver_v19_evidence_deep",
        "class": "V19EvidenceDeepSolver",
    },
    "v19-cross-verify-v2": {
        "module": "agent.reasoning.solver_v19_cross_verify_v2",
        "class": "V19CrossVerifyV2Solver",
    },
    "v19-domain-tuned": {
        "module": "agent.reasoning.solver_v19_domain_tuned",
        "class": "V19DomainTunedSolver",
    },
}

ALL_EXPERIMENTS: list[str] = list(EXPERIMENT_SOLVERS)

# Ablation flag names — collected into exp_config dict passed to solver
ABLATION_FLAGS: list[str] = [
    "enable_numeric",
    "enable_gap",
    "enable_inverse",
    "enable_refute_judge",
    "enable_arbitration",
    "enable_tf_debias",
    "enable_fact_extraction",
    "enable_consistency_check",
]


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(
        description="V15 Experiment Runner: dispatch A-board questions to experimental solvers."
    )
    parser.add_argument(
        "--experiment",
        required=True,
        choices=ALL_EXPERIMENTS,
        help="Which experiment to run (required). Choices: ev-depth, cross-verify, chain-reason.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without real LLM API calls; emit deterministic dummy answers.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Limit number of questions for smoke tests (0 = all questions).",
    )
    parser.add_argument(
        "--domains",
        nargs="*",
        default=None,
        help="Optional domains to include (e.g. financial_reports research).",
    )
    parser.add_argument(
        "--index",
        type=Path,
        default=None,
        help="Path to BM25 index pickle file. Defaults to Settings.index_dir / bm25_index.pkl.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Base output directory. The experiment gets a timestamped sub-directory under this path.",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume from existing answer_results.jsonl in the experiment output directory.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Override number of concurrent question workers.",
    )
    parser.add_argument(
        "--confidence-threshold",
        type=float,
        default=None,
        help="Confidence threshold for conditional cross-verify (default: solver's built-in default of 0.7).",
    )
    # ---- Ablation flags ----------------------------------------------------
    parser.add_argument(
        "--enable-numeric",
        action="store_true",
        help="Enable numeric reasoning ablation.",
    )
    parser.add_argument(
        "--enable-gap",
        action="store_true",
        help="Enable gap-filling ablation.",
    )
    parser.add_argument(
        "--enable-inverse",
        action="store_true",
        help="Enable inverse reasoning ablation.",
    )
    parser.add_argument(
        "--enable-refute-judge",
        action="store_true",
        help="Enable refute-judge ablation.",
    )
    parser.add_argument(
        "--enable-arbitration",
        action="store_true",
        help="Enable arbitration ablation.",
    )
    parser.add_argument(
        "--enable-tf-debias",
        action="store_true",
        help="Enable TF debiasing ablation.",
    )
    parser.add_argument(
        "--enable-fact-extraction",
        action="store_true",
        help="Enable fact extraction ablation.",
    )
    parser.add_argument(
        "--enable-consistency-check",
        action="store_true",
        help="Enable consistency check ablation.",
    )
    args = parser.parse_args()

    exp_name: str = args.experiment

    # Validate experiment name against registry
    if exp_name not in EXPERIMENT_SOLVERS:
        print(f"Unknown experiment: {exp_name}")
        print(f"  Available experiments: {ALL_EXPERIMENTS}")
        sys.exit(1)

    # -----------------------------------------------------------------------
    # Shared infrastructure — built once, reused by the experiment
    # -----------------------------------------------------------------------
    settings = Settings.from_env()
    settings.ensure_dirs()

    questions = load_questions(settings.questions_root, domains=args.domains)
    if args.limit:
        questions = questions[: args.limit]
    print(f"Loaded {len(questions)} A-board questions", flush=True)
    if not questions:
        print("No questions to solve. Exiting.")
        return

    # Load chunk-level BM25 index
    index_path = args.index or settings.index_dir / "bm25_index.pkl"
    if not index_path.exists():
        print(f"BM25 index not found: {index_path}")
        print("  Run scripts/02_build_index.py or scripts/22_build_v15_index.py first.")
        sys.exit(1)
    index = BM25SearchIndex.load(index_path)
    print(f"Index loaded: {index_path}  ({len(index.chunks)} chunks)", flush=True)

    # Optional document-level index
    doc_index_path = settings.index_dir / "document_bm25_index.pkl"
    doc_index = DocumentSearchIndex.load(doc_index_path) if doc_index_path.exists() else None
    print(f"Document index loaded: {doc_index is not None}", flush=True)

    # Shared retriever, compressor, and LLM client
    retriever = Retriever(
        index,
        doc_index=doc_index,
        top_k_per_query=settings.top_k_retrieval,
        fused_top_k=settings.top_k_retrieval,
        strategy=settings.retrieval_strategy,
        blind_top_docs=settings.blind_top_docs,
    )
    compressor = RuleEvidenceCompressor(
        max_chars=settings.max_evidence_chars,
        top_k=settings.top_k_evidence,
    )
    llm = QwenClient(settings, dry_run=args.dry_run)

    max_workers: int = args.workers or settings.question_workers

    # ---- Load runtime config (fixes dead import) ---------------------------
    runtime = load_logicrag_runtime_config()

    # ---- Build experiment config from ablation flags -----------------------
    # Pass every flag so solver constructors receive all entries (True for
    # enabled, False for disabled). Solver defaults are True, so only
    # explicitly passing False flags tells the solver which features the
    # user chose to leave off.
    exp_config: dict[str, bool] = {
        flag: bool(getattr(args, flag, False)) for flag in ABLATION_FLAGS
    }

    # ---- confidence-threshold for conditional-cross-verify ---------------
    if args.confidence_threshold is not None:
        exp_config["confidence_threshold"] = args.confidence_threshold

    # -----------------------------------------------------------------------
    # Run the selected experiment
    # -----------------------------------------------------------------------
    overall_started = time.monotonic()
    print(f"\n{'=' * 60}")
    print(f"  Experiment: {exp_name}")
    print(f"{'=' * 60}")
    _run_experiment(
        name=exp_name,
        questions=questions,
        settings=settings,
        retriever=retriever,
        compressor=compressor,
        llm=llm,
        runtime=runtime,
        exp_config=exp_config,
        max_workers=max_workers,
        args=args,
    )

    elapsed = time.monotonic() - overall_started
    print(f"\nExperiment finished ({elapsed:.1f}s).", flush=True)


# ---------------------------------------------------------------------------
# Per-experiment runner
# ---------------------------------------------------------------------------
def _run_experiment(
    name: str,
    questions: list[Question],
    settings: Settings,
    retriever: Retriever,
    compressor: RuleEvidenceCompressor,
    llm: QwenClient,
    runtime: Any,
    exp_config: dict[str, bool],
    max_workers: int,
    args: argparse.Namespace,
) -> None:
    """Load the solver module lazily and run one experiment over all questions."""

    entry = EXPERIMENT_SOLVERS[name]
    module_path: str = entry["module"]
    class_name: str = entry["class"]

    # ---- Lazy import: solvers are built in Tasks 3-5 --------------------
    try:
        solver_module = importlib.import_module(module_path)
    except ImportError as exc:
        print(f"  SKIPPED: Cannot import solver module '{module_path}'")
        print(f"    Reason: {exc}")
        print(f"    This solver will be implemented in a later task.")
        return

    # Each solver module MUST export the class named in the registry.
    # Constructor signature:
    #   SolverClass(retriever, compressor, llm, runtime, **exp_config)
    # Instance method:
    #   def solve(self, question: Question) -> AnswerResult: ...
    try:
        SolverClass = getattr(solver_module, class_name)
    except AttributeError:
        print(f"  SKIPPED: Module '{module_path}' has no class '{class_name}'.")
        print(f"    Expected: class {class_name}(retriever, compressor, llm, runtime, **exp_config)")
        return

    solver = SolverClass(retriever, compressor, llm, runtime, **exp_config)

    # ---- Output directory -----------------------------------------------
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    if args.output_dir:
        run_dir = args.output_dir / stamp
    else:
        run_dir = (
            Path(settings.outputs_dir)
            / "experiments"
            / name
            / stamp
        )
    run_dir.mkdir(parents=True, exist_ok=True)
    print(f"  Output: {run_dir}", flush=True)

    out_path = run_dir / "answer_results.jsonl"

    # ---- Resume support ------------------------------------------------
    existing_by_qid: dict[str, dict] = {}
    if args.resume and out_path.exists():
        for row in read_jsonl(out_path):
            qid = row.get("qid")
            if qid:
                existing_by_qid[qid] = row

    todo_questions = [q for q in questions if q.qid not in existing_by_qid]
    if existing_by_qid:
        print(
            f"  Checkpoint: {len(existing_by_qid)} already solved, "
            f"{len(todo_questions)} remaining",
            flush=True,
        )

    if not todo_questions:
        print("  All questions already solved (resume).", flush=True)
        rows = [existing_by_qid[q.qid] for q in questions if q.qid in existing_by_qid]
        _post_run_hook(name, run_dir, out_path, rows, args)
        return

    # ---- Solve questions in parallel -----------------------------------
    started = time.monotonic()

    def solve_one(question: Question) -> tuple[str, dict[str, Any]]:
        print(f"  [{name}] solving {question.qid}", flush=True)
        try:
            result = solver.solve(question)
        except Exception as exc:
            # Emit a low-confidence fallback on solver failure so the
            # run can complete and the failure is recorded for auditing.
            print(f"  [{name}] ERROR on {question.qid}: {exc}", flush=True)
            result = AnswerResult(
                qid=question.qid,
                answer="A",
                confidence=0.0,
                evidence=[],
                token_usage=TokenUsage(),
                raw_response="",
                metadata={
                    "answer_format": question.answer_format,
                    "domain": question.domain,
                    "strategy": name,
                    "error": str(exc),
                },
            )
        return question.qid, result.to_dict()

    solved: list[tuple[str, dict[str, Any]]] = parallel_map_ordered(
        todo_questions, solve_one, max_workers=max_workers
    )

    # Reconstruct ordered results preserving original question order
    solved_by_qid: dict[str, dict[str, Any]] = {
        qid: row for qid, row in solved if qid and row
    }

    rows: list[dict[str, Any]] = []
    for q in questions:
        if q.qid in existing_by_qid:
            rows.append(existing_by_qid[q.qid])
        elif q.qid in solved_by_qid:
            rows.append(solved_by_qid[q.qid])
        else:
            print(f"  WARNING: missing result for {q.qid}", flush=True)

    write_jsonl(out_path, rows)
    elapsed = time.monotonic() - started
    print(
        f"  Wrote {len(rows)} results -> {out_path}  ({elapsed:.1f}s)",
        flush=True,
    )

    # ---- Print summary statistics --------------------------------------
    total_usage = TokenUsage()
    answered = 0
    by_domain: dict[str, int] = {}
    for row in rows:
        usage = row.get("token_usage") or {}
        total_usage.add(
            TokenUsage(
                prompt_tokens=int(usage.get("prompt_tokens", 0)),
                completion_tokens=int(usage.get("completion_tokens", 0)),
                total_tokens=int(usage.get("total_tokens", 0)),
            )
        )
        answer = row.get("answer", "")
        if answer:
            answered += 1
        domain = row.get("metadata", {}).get("domain", "?")
        by_domain[domain] = by_domain.get(domain, 0) + 1

    print(
        f"  Summary: {answered}/{len(rows)} answered  "
        f"tokens(p={total_usage.prompt_tokens} c={total_usage.completion_tokens} "
        f"t={total_usage.total_tokens})  "
        f"domains={dict(by_domain)}",
        flush=True,
    )

    # ---- Auto-scoring post-run hook ------------------------------------
    _post_run_hook(name, run_dir, out_path, rows, args)


# ---------------------------------------------------------------------------
# Post-run auto-scoring
# ---------------------------------------------------------------------------
def _post_run_hook(
    name: str,
    run_dir: Path,
    out_path: Path,
    rows: list[dict[str, Any]],
    args: argparse.Namespace,
) -> None:
    """Auto-scoring: compare against gold, write metadata, append score log."""

    # ---- Generate run_metadata.json --------------------------------------
    total_usage = TokenUsage()
    for row in rows:
        usage = row.get("token_usage") or {}
        total_usage.add(TokenUsage(
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            total_tokens=int(usage.get("total_tokens", 0)),
        ))

    # Configuration reflects actual solver behavior: honor args (exp_config).
    configuration: dict[str, bool] = {
        flag: bool(getattr(args, flag, False)) for flag in ABLATION_FLAGS
    }

    run_metadata: dict[str, Any] = {
        "experiment": name,
        "timestamp": datetime.now().isoformat(),
        "question_count": len(rows),
        "answered_count": sum(1 for r in rows if r.get("answer")),
        "dry_run": args.dry_run,
        "limit": args.limit,
        "domains": args.domains,
        "resume": args.resume,
        "configuration": configuration,
        "token_usage": total_usage.to_dict(),
    }

    metadata_path = run_dir / "run_metadata.json"
    with open(metadata_path, "w", encoding="utf-8") as fh:
        json.dump(run_metadata, fh, ensure_ascii=False, indent=2)
    print(f"  Wrote run_metadata.json -> {metadata_path}", flush=True)

    # ---- Generate token_usage.json ---------------------------------------
    token_usage_path = run_dir / "token_usage.json"
    with open(token_usage_path, "w", encoding="utf-8") as fh:
        json.dump(total_usage.to_dict(), fh, ensure_ascii=False, indent=2)
    print(f"  Wrote token_usage.json -> {token_usage_path}", flush=True)

    # ---- Generate evidence.json ------------------------------------------
    evidence_summary: dict[str, Any] = {
        "total_evidence_items": sum(len(row.get("evidence") or []) for row in rows),
        "by_question": {
            row.get("qid", "?"): len(row.get("evidence") or [])
            for row in rows
        },
    }
    evidence_path = run_dir / "evidence.json"
    with open(evidence_path, "w", encoding="utf-8") as fh:
        json.dump(evidence_summary, fh, ensure_ascii=False, indent=2)
    print(f"  Wrote evidence.json -> {evidence_path}", flush=True)

    # ---- Subprocess: compare against gold via 22_compare_gold_vs_v14.py --
    compare_script = ROOT / "scripts" / "22_compare_gold_vs_v14.py"
    gold_path = ROOT / "devsets" / "answer_v3.jsonl"
    report_path = run_dir / "gold_vs_experiment_report.json"

    if not compare_script.exists():
        print(f"  SKIPPED scoring: {compare_script} not found.", flush=True)
        return
    if not gold_path.exists():
        print(f"  SKIPPED scoring: gold file {gold_path} not found.", flush=True)
        return
    if args.dry_run:
        print("  SKIPPED scoring: dry-run mode.", flush=True)
        return

    print(f"  Running gold comparison...", flush=True)
    try:
        subprocess.run(
            [
                sys.executable,
                str(compare_script),
                "--gold", str(gold_path),
                "--v14", str(out_path),
                "--output", str(report_path),
                "--no-diffs",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        print(f"  WARNING: gold comparison failed: {exc.stderr}", flush=True)
        return

    # ---- Append score entry to VERSION_SCORE_LOG.md ----------------------
    if not report_path.exists():
        print(f"  WARNING: report not generated at {report_path}", flush=True)
        return

    try:
        with open(report_path, "r", encoding="utf-8") as fh:
            report = json.load(fh)
    except Exception as exc:
        print(f"  WARNING: could not parse score report: {exc}", flush=True)
        return

    score = report.get("score") or report.get("accuracy")
    match_count = report.get("match_count") or report.get("correct", 0)
    total_count = report.get("total_count") or report.get("total", len(rows))
    diff_count = report.get("diff_count") or report.get("errors", 0)

    score_line = (
        f"## {name} experiment | {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
        f"- **Score**: {score}\n"
        f"- **Match**: {match_count}/{total_count}\n"
        f"- **Diff**: {diff_count}/{total_count}\n"
        f"- **Token usage**: p={total_usage.prompt_tokens} c={total_usage.completion_tokens} t={total_usage.total_tokens}\n"
        f"- **Configuration**: {json.dumps(configuration)}\n"
    )

    score_log_path = ROOT / "VERSION_SCORE_LOG.md"
    with open(score_log_path, "a", encoding="utf-8") as fh:
        fh.write("\n" + score_line)
    print(f"  Appended score entry to {score_log_path}", flush=True)


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    main()
