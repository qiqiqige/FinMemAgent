from __future__ import annotations

"""Simplified 7-step concurrent question processor.

New pipeline (down from 15 steps):
  Step 1: Question parsing & query planning
  Step 2: Two-stage retrieval (BM25 broad recall → Qwen rerank)
  Step 3: Structured evidence assembly
  Step 4: Domain-specialized Qwen reasoning (single call)
  Step 5: Answer normalization & post-processing (rule-based)
  Step 6: Self-consistency verification (hard questions only)
  Step 7: Token tracking & result recording

Each worker thread gets its own QwenClient and Retriever (SQLite connection).
Shared state (budget, consolidation, doc_memory) is thread-safe.
"""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable

from agent.schemas import QuestionRecord
from agent.token_budget import AdaptiveTokenBudget

logger = logging.getLogger("worker_pool")


class ConcurrentProcessor:
    """Process questions concurrently with the simplified 7-step pipeline."""

    def __init__(
        self,
        config: dict[str, Any],
        index_path: str | Path,
        max_workers: int = 8,
        per_question_timeout: int = 600,  # Increased for two-stage retrieval
    ):
        self.config = config
        self.index_path = str(index_path)
        self.max_workers = max_workers
        self.per_question_timeout = per_question_timeout

        # -- shared state -------------------------------------------------
        self.budget_mgr = AdaptiveTokenBudget(config)

        from agent.memory.consolidation import get_session_consolidation
        from agent.memory.doc_memory import get_doc_memory
        from agent.agent_config import get_agent_config

        agent_cfg = get_agent_config()
        self.consolidation = get_session_consolidation(
            interval=agent_cfg.memory.consolidation_interval,
            max_tokens=agent_cfg.memory.consolidation_max_tokens,
        )
        self.doc_memory = get_doc_memory(max_docs=agent_cfg.memory.doc_cache_size)

        from agent.reasoning.model_router import init_model_router
        init_model_router(config)

        # -- per-worker thread-local storage ------------------------------
        self._thread_local = threading.local()

    # ------------------------------------------------------------------
    # Per-worker resource factories
    # ------------------------------------------------------------------

    def _get_qwen(self):
        if not hasattr(self._thread_local, "qwen"):
            from agent.qwen_client import QwenClient
            self._thread_local.qwen = QwenClient(self.config)
        return self._thread_local.qwen

    def _get_retriever(self):
        if not hasattr(self._thread_local, "retriever"):
            from agent.retrieval.retriever import Retriever
            self._thread_local.retriever = Retriever(self.index_path)
        return self._thread_local.retriever

    # ==================================================================
    # 7-Step Single-Question Pipeline
    # ==================================================================

    def _process_one(
        self,
        question_data: dict[str, Any],
        index: int,
    ) -> dict[str, Any]:
        """Execute the simplified 7-step pipeline for ONE question."""
        qwen = self._get_qwen()
        retriever = self._get_retriever()

        # --- Parse question ------------------------------------------------
        qid = question_data.get("qid", f"Q{index}")
        domain = question_data.get("domain", "")
        answer_format = question_data.get("answer_format", "mcq")
        split = question_data.get("split", "A")

        q = QuestionRecord(
            qid=qid,
            domain=domain,
            split=split,
            question=question_data.get("question", ""),
            options=question_data.get("options", {}),
            answer_format=answer_format,
            qtype=question_data.get("type", ""),
            doc_ids=question_data.get("doc_ids", []),
            source_path=question_data.get("source_path", ""),
        )

        # ================================================================
        # Step 1: Question parsing & query planning
        # ================================================================
        difficulty = self.budget_mgr.estimate_difficulty(q)
        budget = self.budget_mgr.allocate(q)

        from agent.retrieval.question_parser import parse_question
        query_plan = parse_question(q)

        # ================================================================
        # Step 2: Two-stage retrieval
        # ================================================================
        retrieval_result = retriever.retrieve_for_question(
            q, query_plan, top_k=30, qwen_client=qwen
        )
        merged = retrieval_result.get("merged", [])
        evidence_by_option = retrieval_result.get("evidence_by_option", {})

        # ================================================================
        # Step 3: Structured evidence assembly
        # ================================================================
        from agent.retrieval.evidence_builder import build_structured_evidence

        evidence_text, ev_stats = build_structured_evidence(
            merged_chunks=merged,
            evidence_by_option=evidence_by_option,
            q=q,
            max_tokens=budget.evidence,
        )

        # Inject session knowledge for questions after the first
        if index > 0:
            doc_knowledge = self.consolidation.get_accumulated_knowledge(q.doc_ids)
            if doc_knowledge:
                evidence_text = (
                    f"【历史会话知识 — 仅供参考，以当前证据为准】\n{doc_knowledge}\n\n"
                    + evidence_text
                )

        # ================================================================
        # Step 4: Domain-specialized Qwen reasoning (SINGLE CALL)
        # ================================================================
        from agent.reasoning.qwen_reasoner import reason_with_qwen
        from agent.agent_config import get_agent_config

        agent_cfg = get_agent_config()
        use_sc = (
            difficulty == "hard"
            and agent_cfg.reasoning.enable_self_consistency
        )

        result = reason_with_qwen(
            q=q,
            evidence_text=evidence_text,
            qwen_client=qwen,
            difficulty=difficulty,
            use_self_consistency=use_sc,
        )

        # ================================================================
        # Step 5: Answer normalization & post-processing (rule-based)
        # ================================================================
        from agent.reasoning.qwen_reasoner import post_process_answer

        post = post_process_answer(
            answer=result["answer"],
            judgments=result.get("judgments", []),
            answer_format=answer_format,
            options=q.options,
            domain=q.domain,
            confidence=result.get("confidence", 0.5),
        )

        result["answer"] = post["answer"]

        if post.get("needs_revision") and difficulty != "easy":
            # For medium/hard questions with format issues, do one retry
            # with explicit format reminder
            try:
                retry_messages = _build_retry_prompt(
                    q, evidence_text, post["issues"]
                )
                retry_data = qwen.chat_json_for_stage(
                    retry_messages,
                    stage="option_judge",
                    difficulty=difficulty,
                    max_tokens=4096,
                )
                if isinstance(retry_data, list):
                    retry_data = retry_data[0] if (retry_data and isinstance(retry_data[0], dict)) else {}
                if isinstance(retry_data, dict):
                    retry_usage = retry_data.pop("_usage", {})
                    retry_answer = retry_data.get("final_answer", "")
                    # Strict format validation
                    if retry_answer:
                        raw = retry_answer.upper().strip()
                        # Strip non-ABCD characters
                        cleaned = "".join(c for c in raw if c in "ABCD")
                        # Deduplicate
                        cleaned = "".join(sorted(set(cleaned)))
                        # Sort for multi-select
                        if answer_format == "multi":
                            cleaned = "".join(sorted(cleaned))
                        elif answer_format in ("mcq", "tf"):
                            cleaned = cleaned[0] if cleaned else ""
                        # Validate: must have valid letters, no duplicates
                        if cleaned and len(cleaned) == len(set(cleaned)):
                            result["answer"] = cleaned
                            result["mode"] = "retry_fixed"
                            result["prompt_tokens"] += retry_usage.get("prompt_tokens", 0)
                            result["completion_tokens"] += retry_usage.get("completion_tokens", 0)
            except Exception:
                pass  # Keep original answer on retry failure

        # ================================================================
        # Step 6: Self-consistency (hard questions, optional 2nd call)
        # ================================================================
        # Already handled in Step 4 via reason_with_qwen use_self_consistency

        # ================================================================
        # Step 7: Token tracking & result recording
        # ================================================================
        prompt_tokens = result.get("prompt_tokens", 0)
        completion_tokens = result.get("completion_tokens", 0)
        total_tokens = prompt_tokens + completion_tokens
        self.budget_mgr.report_spent(total_tokens)

        # Session consolidation
        learned = ""
        for j in result.get("judgments", []):
            if j.get("verdict") == "true" and j.get("reason"):
                learned += f"{j.get('reason', '')[:80]}; "
        self.consolidation.add_result(
            q.doc_ids, q.question, result["answer"], learned[:200]
        )

        # Periodically consolidate
        for doc_id in q.doc_ids:
            if self.consolidation.should_consolidate(doc_id):
                self.consolidation.consolidate(doc_id, qwen)

        # ================================================================
        # Assemble final record
        # ================================================================
        evidence_ids = [f"E{j + 1}" for j in range(min(12, len(merged)))]

        return {
            "qid": qid,
            "answer": result["answer"],
            "mode": result.get("mode", "qwen_reasoned"),
            "evidence_ids": evidence_ids,
            "judgments": result.get("judgments", []),
            "reasoning_chain": result.get("reasoning", ""),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            # Extra diagnostics
            "_retrieval_stats": retrieval_result.get("stage2_stats", {}),
            "_evidence_stats": ev_stats,
            "_difficulty": difficulty,
        }

    # ------------------------------------------------------------------
    # Concurrent dispatcher
    # ------------------------------------------------------------------

    def process_all(
        self,
        questions: list[dict[str, Any]],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Process all questions concurrently, returning results in original order."""
        n = len(questions)
        results_by_index: dict[int, dict[str, Any]] = {}

        workers = min(self.max_workers, n)
        print(f"[worker_pool] ConcurrentProcessor: {n} questions, {workers} workers")
        print(f"[worker_pool] Pipeline: 7-step (parse → retrieve → assemble → reason → normalize → verify → record)")

        use_builtin_pbar = progress_callback is None
        if use_builtin_pbar:
            from agent.utils.progress import ProgressBar
            pbar = ProgressBar(
                total=n, desc="  Answering", width=25, unit="questions",
            )

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(self._process_one, q, i): i
                for i, q in enumerate(questions)
            }

            for future in as_completed(futures):
                idx = futures[future]
                try:
                    result = future.result(timeout=self.per_question_timeout)
                    results_by_index[idx] = result
                except Exception as exc:
                    qid = questions[idx].get("qid", f"Q{idx}")
                    # Non-A-biased fallback
                    qdata = questions[idx]
                    fallback_answer = _safe_fallback(qdata)
                    results_by_index[idx] = {
                        "qid": qid,
                        "answer": fallback_answer,
                        "mode": "error",
                        "error": str(exc)[:200],
                        "evidence_ids": [],
                        "judgments": [],
                        "reasoning_chain": "",
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "total_tokens": 0,
                    }

                if use_builtin_pbar:
                    pbar.update()
                elif progress_callback:
                    try:
                        progress_callback(len(results_by_index), n)
                    except Exception:
                        pass

        if use_builtin_pbar:
            pbar.close()

        # Report budget and stats
        spent = self.budget_mgr.spent
        remaining = self.budget_mgr.remaining
        print(f"[worker_pool] Token budget: {spent:,} spent, {remaining:,} remaining")

        # Log summary statistics
        modes: dict[str, int] = {}
        errors_count = 0
        for r in results_by_index.values():
            mode = r.get("mode", "unknown")
            modes[mode] = modes.get(mode, 0) + 1
            if r.get("error"):
                errors_count += 1
                logger.warning("Question %s failed: %s", r.get("qid"), r.get("error", "")[:200])

        logger.info("Run complete: %d questions, modes=%s, errors=%d, tokens=%d",
                     n, dict(modes), errors_count, spent)

        return [results_by_index[i] for i in range(n)]


def _build_retry_prompt(
    q: QuestionRecord,
    evidence_text: str,
    issues: list[str],
) -> list[dict[str, str]]:
    """Build a retry prompt that addresses format/consistency issues."""
    import json
    from agent.reasoning.prompts.domain_prompts import get_domain_system_prompt

    system = get_domain_system_prompt(q.domain)

    # Inject domain special rules from playbooks
    try:
        from agent.reasoning.domain_playbooks import get_special_rules, get_prompt_appendix
        special_rules = get_special_rules(q.domain)
        if special_rules:
            system += "\n\n【领域关键规则 — 请严格遵守】\n"
            for i, rule in enumerate(special_rules, 1):
                system += f"{i}. {rule}\n"
        appendix = get_prompt_appendix(q.domain)
        if appendix:
            system += "\n" + appendix
    except ImportError:
        pass

    issues_text = "\n".join(f"- {i}" for i in issues)
    system += f"\n\n⚠️ 上次回答存在以下问题，请修正：\n{issues_text}\n请确保格式正确、每个判断都有证据引用。"

    user_data = {
        "qid": q.qid,
        "answer_format": q.answer_format,
        "question": q.question,
        "options": q.options,
        "evidence": evidence_text,
        "instruction": "请修正上次回答的问题，确保答案格式正确、判断有据。",
    }

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user_data, ensure_ascii=False)},
    ]


def _safe_fallback(qdata: dict[str, Any]) -> str:
    """Generate a safe fallback answer that avoids A-bias.

    Uses option text characteristics to pick the most plausible answer
    rather than defaulting to 'A'. When scores are close, uses question
    hash for deterministic but unbiased tiebreaking.
    """
    import re
    import hashlib

    options = qdata.get("options", {})
    answer_format = qdata.get("answer_format", "mcq")
    question = qdata.get("question", "")

    if not options:
        return "A"

    # Score each option by text length + keyword overlap with question
    q_words = set(re.findall(r'[一-鿿]{2,4}', question))
    scores: dict[str, float] = {}
    for letter, text in sorted(options.items()):
        score = float(len(text))
        o_words = set(re.findall(r'[一-鿿]{2,4}', text))
        score += len(q_words & o_words) * 10
        scores[letter] = score

    if answer_format == "multi":
        # Return all options above median score
        median = sorted(scores.values())[len(scores) // 2] if scores else 0
        return "".join(sorted(k for k, v in scores.items() if v >= median))
    else:
        # Return highest scoring option, with hash-based tiebreaker
        best_score = max(scores.values()) if scores else 0
        top = [k for k, v in scores.items() if v >= best_score * 0.95]
        if len(top) == 1:
            return top[0]
        q_hash = int(hashlib.md5(question.encode()).hexdigest()[:8], 16)
        return sorted(top)[q_hash % len(top)]
