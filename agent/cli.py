from __future__ import annotations

"""FinMemAgent CLI V2 — main entry point with full V2 pipeline.

Integrates all V2 modules: CoT reasoning, working memory, iterative retrieval,
hierarchical evidence, session consolidation, and 4-layer post-processing.
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

from agent.config import load_config


def _load_questions(
    questions_dir: str | Path,
    split: str = "A",
    limit: int | None = None,
    random_sample: bool = False,
) -> list[dict[str, Any]]:
    """Load questions from JSON files in the public dataset."""
    questions_dir = Path(questions_dir)
    all_questions: list[dict[str, Any]] = []

    group_dir = questions_dir / f"group_{split.lower()}"
    if not group_dir.exists():
        group_dir = questions_dir

    for json_path in sorted(group_dir.glob("*_questions.json")):
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            for q in data:
                q["source_path"] = str(json_path)
                all_questions.append(q)
        elif isinstance(data, dict):
            for q in data.get("questions", []):
                q["source_path"] = str(json_path)
                all_questions.append(q)

    if random_sample and limit and limit < len(all_questions):
        random.seed(42)
        all_questions = random.sample(all_questions, limit)
    elif limit:
        all_questions = all_questions[:limit]

    return all_questions


# ===========================================================================
# parse-docs command
# ===========================================================================

def cmd_parse_docs(config: dict[str, Any]) -> None:
    """Parse all documents (PDF/HTML/TXT) concurrently and produce JSONL files.

    Two-phase pipeline:
    1. Phase 1 — parse all files in parallel via ThreadPoolExecutor.
       Workers return self-contained ``FileParseResult`` objects; the main
       thread merges them into the shared lists after all workers complete.
    2. Phase 2 — extract metadata for all docs in parallel.
       Metadata is applied to doc records and registry in the main thread.

    Architecture guarantees output identical to serial processing:
    deterministic file ordering (results_by_index), isolated per-worker
    QwenClient instances (threading.local), and zero shared-state mutation
    during worker execution.
    """
    paths_cfg = config.get("paths", {})
    proc_dir = Path(paths_cfg.get("processed_data", "processed_data"))
    proc_dir.mkdir(parents=True, exist_ok=True)

    raw_base = Path("public_dataset_a/public_dataset_upload/raw")
    if not raw_base.exists():
        raw_base = Path("../public_dataset_a/public_dataset_upload/raw")

    preprocess_cfg = config.get("preprocessing", {})
    use_structure = preprocess_cfg.get("use_structure", True)
    use_docling = preprocess_cfg.get("use_docling", False)
    parse_html_enabled = preprocess_cfg.get("parse_html", True)
    parse_txt_enabled = preprocess_cfg.get("parse_txt", True)
    html_use_qwen = preprocess_cfg.get("html_use_qwen", True)

    # Collect all files by format (case-insensitive + dedup via scan_raw_files)
    from agent.preprocessing.registry import scan_raw_files
    pdf_files = scan_raw_files(raw_base, ('.pdf',))
    html_files = scan_raw_files(raw_base, ('.html',))
    txt_files = scan_raw_files(raw_base, ('.txt',))

    # Build ordered file_items list (deterministic: PDF → HTML → TXT)
    file_items: list[tuple[Path, str]] = []
    for f in pdf_files:
        file_items.append((f, "pdf"))
    if parse_html_enabled:
        for f in html_files:
            file_items.append((f, "html"))
    if parse_txt_enabled:
        for f in txt_files:
            file_items.append((f, "txt"))

    total_files = len(file_items)
    print(f"Found {len(pdf_files)} PDF + {len(html_files)} HTML + "
          f"{len(txt_files)} TXT files ({total_files} total)")

    # --- Phase 1: Parse all files concurrently ---
    max_workers = preprocess_cfg.get("max_workers", 4)
    print(f"Phase 1: parsing files with {max_workers} workers...")

    from agent.preprocessing.concurrent_parser import PreprocessingPipeline
    pipeline = PreprocessingPipeline(config, max_workers=max_workers)

    results = pipeline.process_phase1(
        file_items,
        html_use_qwen=html_use_qwen,
        use_docling=use_docling,
        use_structure=use_structure,
    )

    # --- Merge Phase 1 results (main thread — zero concurrency concerns) ---
    from agent.preprocessing.registry import DocumentRegistry

    registry = DocumentRegistry()
    all_blocks: list[dict[str, Any]] = []
    all_chunks: list[dict[str, Any]] = []
    all_docs: list[dict[str, Any]] = []
    all_tables: list[dict[str, Any]] = []
    all_clauses: list[dict[str, Any]] = []
    all_entities: list[dict[str, Any]] = []
    parse_quality: list[dict[str, Any]] = []

    for r in results:
        all_blocks.extend(r.blocks)
        all_chunks.extend(r.chunks)
        all_tables.extend(r.tables)
        all_clauses.extend(r.clauses)
        all_docs.append(r.doc_record)
        parse_quality.append(r.parse_quality)
        if r.doc_record:
            registry.register_doc(
                doc_id=r.doc_id, domain=r.domain,
                title=Path(r.source_path).name if r.source_path else r.doc_id,
                source_path=r.source_path, source_type=r.file_type,
            )

    # --- Phase 2: Extract metadata concurrently ---
    if preprocess_cfg.get("metadata_extraction", True) and all_docs:
        print(f"\nPhase 2: extracting metadata with {max_workers} workers...")
        meta_results = pipeline.process_phase2(all_docs, all_blocks)

        # Inject metadata into doc records (main thread)
        for doc in all_docs:
            did = doc["doc_id"]
            if did in meta_results:
                m = meta_results[did]
                doc["year"] = int(m.get("year", "0") or "0")
                doc["company"] = m.get("company", "")
                doc["product"] = m.get("product", "")
                doc["doc_type"] = m.get("doc_type", "")

        # Update registry entries (main thread)
        for doc_id, meta in meta_results.items():
            if doc_id in registry._docs:
                entry = registry._docs[doc_id]
                entry.company = meta.get("company", "")
                entry.product = meta.get("product", "")
                year_str = meta.get("year", "")
                if year_str and year_str.isdigit():
                    entry.year = int(year_str)

        print(f"  Metadata extracted for {len(meta_results)} documents")

    # --- Write outputs ---
    def _write_jsonl(path: Path, items: list[dict[str, Any]]) -> None:
        with open(path, "w", encoding="utf-8") as f:
            for item in items:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")

    _write_jsonl(proc_dir / "blocks.jsonl", all_blocks)
    _write_jsonl(proc_dir / "chunks.jsonl", all_chunks)
    _write_jsonl(proc_dir / "documents.jsonl", all_docs)
    _write_jsonl(proc_dir / "tables.jsonl", all_tables)
    _write_jsonl(proc_dir / "clauses.jsonl", all_clauses)
    _write_jsonl(proc_dir / "entities.jsonl", all_entities)
    _write_jsonl(proc_dir / "parse_quality.jsonl", parse_quality)
    registry.to_jsonl(proc_dir / "document_registry.jsonl")

    # Summary
    heading_count = sum(1 for b in all_blocks if b.get("block_type") == "heading")
    table_count = sum(1 for b in all_blocks if b.get("block_type") == "table")
    clause_count = sum(1 for b in all_blocks if b.get("block_type") == "clause")
    print(f"\nDone: {len(all_docs)} docs, {len(all_blocks)} blocks, {len(all_chunks)} chunks")
    print(f"Structure: {heading_count} headings, {table_count} tables, {clause_count} clauses")


# ===========================================================================
# build-index command
# ===========================================================================

def cmd_build_index(config: dict[str, Any]) -> None:
    """Build FTS5 and structured indexes, including doc summaries."""
    paths_cfg = config.get("paths", {})
    proc_dir = Path(paths_cfg.get("processed_data", "processed_data"))
    index_dir = Path(paths_cfg.get("index_store", "index_store"))
    index_dir.mkdir(parents=True, exist_ok=True)
    index_path = index_dir / "financeagent.sqlite"

    from agent.indexing.build_fts import build_index
    result = build_index(proc_dir, index_path)
    print(f"Index built: {result}")

    # Generate doc summaries (Tier 1 summarization)
    from agent.indexing.progressive_index import add_doc_summaries_to_index
    from agent.qwen_client import QwenClient
    qwen = QwenClient(config)
    count = add_doc_summaries_to_index(index_path, proc_dir, qwen)
    print(f"Doc summaries: {count} generated")


# ===========================================================================
# answer command
# ===========================================================================

def cmd_answer(
    config: dict[str, Any],
    split: str = "A",
    limit: int | None = None,
    random_sample: bool = False,
    workers: int = 8,
) -> None:
    """Run the V2 answer pipeline with all optimizations and concurrency."""
    paths_cfg = config.get("paths", {})

    # Allow override from config
    workers = config.get("concurrency", {}).get("max_workers", workers)

    # Load questions
    questions_dir = Path("public_dataset_a/public_dataset_upload/questions")
    if not questions_dir.exists():
        questions_dir = Path("../public_dataset_a/public_dataset_upload/questions")

    raw_questions = _load_questions(questions_dir, split, limit, random_sample)
    print(f"Loaded {len(raw_questions)} questions (split={split})")

    # Load index
    index_path = Path(paths_cfg.get("index_store", "index_store")) / "financeagent.sqlite"
    if not index_path.exists():
        print("Index not found. Run build-index first.")
        sys.exit(1)

    # Quick API availability check (non-blocking)
    from agent.qwen_client import QwenClient
    _check_qwen = QwenClient(config)
    if not _check_qwen.available():
        print("WARNING: Qwen API not configured (set DASHSCOPE_API_KEY env var)")

    # Initialize singletons (ModelRouter, AgentConfig) before concurrent processing
    from agent.reasoning.model_router import init_model_router
    from agent.agent_config import init_agent_config
    init_model_router(config)
    init_agent_config(config)

    # Pre-load document summaries for first-question injection
    from agent.indexing.progressive_index import _load_doc_summaries_from_index
    from agent.memory.consolidation import SessionConsolidation
    doc_summaries = _load_doc_summaries_from_index(index_path)
    if doc_summaries:
        SessionConsolidation.set_doc_summaries(doc_summaries)
        print(f"Loaded {len(doc_summaries)} doc summaries for context injection")

    # Run concurrent pipeline
    from agent.concurrency.worker_pool import ConcurrentProcessor

    processor = ConcurrentProcessor(
        config=config,
        index_path=str(index_path),
        max_workers=workers,
        per_question_timeout=config.get("concurrency", {}).get("per_question_timeout", 300),
    )

    results = processor.process_all(raw_questions)  # uses built-in ProgressBar

    # Write outputs — aggregate token counts from results
    outputs_dir = Path(paths_cfg.get("outputs", "outputs")) / "run_current"
    outputs_dir.mkdir(parents=True, exist_ok=True)

    total_prompt = sum(r.get("prompt_tokens", 0) for r in results)
    total_completion = sum(r.get("completion_tokens", 0) for r in results)

    from agent.submission.writer import write_answer_csv, write_evidence_json
    write_answer_csv(
        results, outputs_dir / "answer.csv",
        total_prompt_tokens=total_prompt,
        total_completion_tokens=total_completion,
    )
    write_evidence_json(results, outputs_dir / "evidence.json")

    print(f"\n{'='*50}")
    print(f"Done: {len(results)} questions answered")
    print(f"Token usage: {total_prompt + total_completion:,} total "
          f"({total_prompt:,} prompt + {total_completion:,} completion)")
    print(f"Output: {outputs_dir / 'answer.csv'}")

    # Print consolidation stats
    stats = processor.consolidation.get_stats()
    print(f"Session: {stats['documents_tracked']} docs tracked, "
          f"{stats['total_questions']} questions, "
          f"{stats['consolidated_count']} consolidated")


# ===========================================================================
# evaluate command
# ===========================================================================

def cmd_evaluate(config: dict[str, Any], pred_csv: str, gold_csv: str) -> None:
    """Evaluate predictions against gold answers."""
    from agent.evaluation.local_eval import read_gold_csv, read_pred_csv, evaluate_answers, evaluate_by_domain

    gold = read_gold_csv(gold_csv)
    preds, total_tokens = read_pred_csv(pred_csv)

    metrics = evaluate_answers(gold, preds, total_tokens)
    domain_metrics = evaluate_by_domain(gold, preds)

    print(f"\n{'='*50}")
    print(f"Evaluation Results")
    print(f"{'='*50}")
    print(f"Total questions: {metrics['total']}")
    print(f"Correct: {metrics['correct']}")
    print(f"Accuracy: {metrics['accuracy']:.2%}")
    print(f"Total tokens: {metrics['total_tokens']:,}")
    print(f"Token score: {metrics['token_score']:.4f}")
    print(f"Final score: {metrics['final_score']:.2f}")
    print(f"\nBy domain:")
    for domain, dm in sorted(domain_metrics.items()):
        print(f"  {domain}: {dm['accuracy']:.2%} ({dm['correct']}/{dm['total']})")
    print(f"\nErrors ({len(metrics['errors'])}):")
    for err in metrics['errors'][:20]:
        print(f"  {err['qid']}: gold={err['gold']} pred={err['pred']}")


# ===========================================================================
# run-pipeline command — end-to-end pipeline
# ===========================================================================

def cmd_run_pipeline(
    config: dict[str, Any],
    split: str = "A",
    limit: int = 100,
    workers: int = 8,
) -> None:
    """Run the full competition pipeline: parse-docs → build-index → answer.

    Each stage reports its own progress bar and elapsed time.
    A failure in any stage halts the pipeline.
    """
    import time as _time
    from agent.utils.progress import _format_time

    t_start = _time.monotonic()

    # ── Stage 1: Document Preprocessing ──────────────────────────────────
    print("=" * 60)
    print("STAGE 1/3: Document Preprocessing (parse-docs)")
    print("=" * 60)
    t1 = _time.monotonic()
    try:
        cmd_parse_docs(config)
    except Exception as exc:
        print(f"\nFATAL: parse-docs failed — {exc}")
        sys.exit(1)
    print(f"  Stage 1 completed in {_format_time(_time.monotonic() - t1)}\n")

    # ── Stage 2: Index Building ──────────────────────────────────────────
    print("=" * 60)
    print("STAGE 2/3: Index Building (build-index)")
    print("=" * 60)
    t2 = _time.monotonic()
    try:
        cmd_build_index(config)
    except Exception as exc:
        print(f"\nFATAL: build-index failed — {exc}")
        sys.exit(1)
    print(f"  Stage 2 completed in {_format_time(_time.monotonic() - t2)}\n")

    # ── Stage 3: Question Answering ──────────────────────────────────────
    print("=" * 60)
    print(f"STAGE 3/3: Answering {limit} questions (split={split}, workers={workers})")
    print("=" * 60)
    t3 = _time.monotonic()
    cmd_answer(config, split=split, limit=limit, workers=workers)
    print(f"  Stage 3 completed in {_format_time(_time.monotonic() - t3)}")

    # ── Total ────────────────────────────────────────────────────────────
    print("\n" + "=" * 60)
    print(f"PIPELINE COMPLETE — Total time: {_format_time(_time.monotonic() - t_start)}")
    print("=" * 60)


# ===========================================================================
# Main
# ===========================================================================

def main() -> None:
    parser = argparse.ArgumentParser(description="FinMemAgent V2 — AFAC2026 Competition Agent")
    parser.add_argument("--config", type=str, default="configs/default.yaml",
                        help="Path to YAML config file")

    sub = parser.add_subparsers(dest="command", help="Commands")

    sub.add_parser("parse-docs", help="Parse PDFs into processed JSONL")
    sub.add_parser("build-index", help="Build FTS5 + structured indexes + doc summaries")

    ans = sub.add_parser("answer", help="Run V2 answer pipeline")
    ans.add_argument("--split", type=str, default="A", choices=["A", "B"])
    ans.add_argument("--limit", type=int, default=None)
    ans.add_argument("--random", action="store_true", default=False)
    ans.add_argument("--workers", type=int, default=8,
                    help="Number of concurrent worker threads (default: 8)")

    evl = sub.add_parser("evaluate", help="Evaluate predictions")
    evl.add_argument("--pred", type=str, required=True)
    evl.add_argument("--gold", type=str, required=True)

    run_all = sub.add_parser("run-pipeline", help="End-to-end: parse-docs → build-index → answer")
    run_all.add_argument("--split", type=str, default="A", choices=["A", "B"])
    run_all.add_argument("--limit", type=int, default=100)
    run_all.add_argument("--workers", type=int, default=8,
                         help="Number of concurrent worker threads (default: 8)")

    args = parser.parse_args()
    config = load_config(args.config)

    if args.command == "parse-docs":
        cmd_parse_docs(config)
    elif args.command == "build-index":
        cmd_build_index(config)
    elif args.command == "answer":
        cmd_answer(config, split=args.split, limit=args.limit,
                   random_sample=args.random, workers=args.workers)
    elif args.command == "evaluate":
        cmd_evaluate(config, pred_csv=args.pred, gold_csv=args.gold)
    elif args.command == "run-pipeline":
        cmd_run_pipeline(config, split=args.split, limit=args.limit,
                         workers=args.workers)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
