from __future__ import annotations

"""Pipeline Service — reusable agent pipeline for API access.

Refactors the 15-step pipeline from cli.py cmd_answer() into a class
that can be called programmatically without CLI args.
"""

import time
from pathlib import Path
from typing import Any, Callable

from agent.schemas import QuestionRecord, TokenBudget
from agent.config import load_config


class PipelineService:
    """Reusable financial QA pipeline service.

    Initializes all components once and provides answer_question()
    and answer_batch() methods for programmatic use.

    Usage:
        service = PipelineService("configs/default.yaml", "index_store/financeagent.sqlite")
        result = service.answer_question(question_dict)
    """

    def __init__(self, config_path: str = "configs/default.yaml", index_path: str = ""):
        self._config = load_config(config_path)

        # Resolve index path
        if not index_path:
            paths_cfg = self._config.get("paths", {})
            index_path = str(Path(paths_cfg.get("index_store", "index_store")) / "financeagent.sqlite")

        self.index_path = index_path

        # Lazy-initialized components
        self._retriever = None
        self._qwen = None
        self._budget_mgr = None
        self._doc_memory = None
        self._consolidation = None
        self._agent_cfg = None
        self._doc_summaries_loaded = False

        # Stats
        self.total_questions = 0
        self.total_tokens = 0

    # ------------------------------------------------------------------
    # Lazy initialization
    # ------------------------------------------------------------------

    @property
    def retriever(self):
        if self._retriever is None:
            from agent.retrieval.retriever import Retriever
            self._retriever = Retriever(self.index_path)
        return self._retriever

    @property
    def qwen(self):
        if self._qwen is None:
            from agent.qwen_client import QwenClient
            self._qwen = QwenClient(self._config)
            # Initialize ModelRouter after QwenClient
            from agent.reasoning.model_router import init_model_router
            init_model_router(self._config)
        return self._qwen

    @property
    def budget_mgr(self):
        if self._budget_mgr is None:
            from agent.token_budget import AdaptiveTokenBudget
            self._budget_mgr = AdaptiveTokenBudget(self._config)
        return self._budget_mgr

    @property
    def doc_memory(self):
        if self._doc_memory is None:
            from agent.memory.doc_memory import get_doc_memory
            from agent.agent_config import get_agent_config
            cfg = get_agent_config()
            self._doc_memory = get_doc_memory(max_docs=cfg.memory.doc_cache_size)
        return self._doc_memory

    @property
    def consolidation(self):
        if self._consolidation is None:
            from agent.memory.consolidation import get_session_consolidation
            from agent.agent_config import get_agent_config
            cfg = get_agent_config()
            self._consolidation = get_session_consolidation(
                interval=cfg.memory.consolidation_interval,
                max_tokens=cfg.memory.consolidation_max_tokens,
            )
        return self._consolidation

    # ------------------------------------------------------------------
    # Main API
    # ------------------------------------------------------------------

    def answer_question(
        self,
        question_data: dict[str, Any],
        progress_callback: Callable[[str, dict], None] | None = None,
    ) -> dict[str, Any]:
        """Answer a single question.

        Args:
            question_data: Dict with qid, domain, question, options, answer_format,
                          doc_ids, split, etc.
            progress_callback: Optional callback(step_name, step_data) for progress reporting.

        Returns:
            {qid, answer, mode, confidence, judgments, reasoning_chain,
             evidence_ids, prompt_tokens, completion_tokens, total_tokens}
        """
        # Initialize AgentConfig if needed
        from agent.agent_config import get_agent_config, init_agent_config
        try:
            agent_cfg = get_agent_config()
        except Exception:
            agent_cfg = init_agent_config(self._config)

        # Load doc summaries for first-question injection
        if not self._doc_summaries_loaded:
            self._load_doc_summaries()

        qid = question_data.get("qid", f"Q{self.total_questions + 1}")
        domain = question_data.get("domain", "")
        answer_format = question_data.get("answer_format", "mcq")
        split = question_data.get("split", "A")

        q = QuestionRecord(
            qid=qid, domain=domain, split=split,
            question=question_data.get("question", ""),
            options=question_data.get("options", {}),
            answer_format=answer_format,
            qtype=question_data.get("type", ""),
            doc_ids=question_data.get("doc_ids", []),
            source_path=question_data.get("source_path", ""),
        )

        from agent.retrieval.question_parser import parse_question
        from agent.retrieval.evidence_packer import pack_evidence_progressive
        from agent.memory.fact_memory import extract_facts
        from agent.memory.compression import compress_evidence
        from agent.memory.working_memory import WorkingMemory
        from agent.reasoning.option_judge import option_judge_batch, option_judge_with_consistency
        from agent.reasoning.domain_calculator import verify_option_calculation
        from agent.reasoning.domain_playbooks import get_prompt_appendix, is_calculator_enabled
        from agent.reasoning.verifier import verify as run_verifier
        from agent.reasoning.self_check import self_check as run_self_check
        from agent.reasoning.answer_normalizer import normalize_answer
        from agent.reasoning.consistency import post_process_answer

        # 1. Difficulty
        difficulty = self.budget_mgr.estimate_difficulty(q)
        budget = self.budget_mgr.allocate(q)
        if progress_callback:
            progress_callback("difficulty", {"difficulty": difficulty, "budget": budget.__dict__})

        # 2. Query planning
        query_plan = parse_question(q)

        # 3. Retrieval
        retrieval_result = self.retriever.retrieve_for_question(q, query_plan)
        merged = retrieval_result.get("merged", [])

        # 3a. Rerank
        from agent.retrieval.rerank_qwen import should_rerank, rerank_chunks
        if self._config.get("retrieval", {}).get("rerank_enabled", True) and should_rerank(merged):
            merged = rerank_chunks(merged, q.question, q.options, self.qwen)

        # 3b. Dynamic summarization
        from agent.retrieval.dynamic_summarizer import summarize_chunks_batch
        if self._config.get("retrieval", {}).get("dynamic_summarize", True):
            all_keywords = list(query_plan.keywords) + list(query_plan.metrics)
            merged = summarize_chunks_batch(merged, all_keywords, list(q.options.values()))

        # 4. Evidence packing
        max_chunks_per = self._config.get("retrieval", {}).get("max_chunks_per_option", 3)
        evidence_text, pack_stats = pack_evidence_progressive(
            merged, retrieval_result.get("evidence_by_option", {}),
            q.options, max_tokens=budget.evidence,
            max_chunks_per_option=max_chunks_per,
        )

        # 5. Session knowledge
        doc_knowledge = self.consolidation.get_accumulated_knowledge(q.doc_ids)
        if doc_knowledge:
            evidence_text = doc_knowledge + "\n\n" + evidence_text

        # 6. Fact extraction
        facts = extract_facts(merged, self.qwen, domain)

        # 7. Compression
        evidence_char_limit = budget.evidence * 2
        if len(evidence_text) > evidence_char_limit:
            evidence_text = compress_evidence(
                merged, self.qwen, q.question, q.options,
                max_tokens=budget.evidence, facts=facts,
            )

        # 8. Working memory
        wm = WorkingMemory()
        wm.qid = qid
        wm.domain = domain
        wm.answer_format = answer_format

        # 9. Option judging (multi-model routing by difficulty)
        domain_appendix = get_prompt_appendix(domain)
        if difficulty == "hard" and self._config.get("reasoning", {}).get("self_consistency", True):
            result = option_judge_with_consistency(
                q, evidence_text, self.qwen, domain_appendix, difficulty=difficulty,
            )
        else:
            result = option_judge_batch(
                q, evidence_text, self.qwen, domain_appendix, difficulty=difficulty,
            )

        if result.get("reasoning_chain"):
            wm.final_reasoning_chain = result["reasoning_chain"]
        for j in result.get("judgments", []):
            wm.record_confidence(j["option"], j.get("confidence", 0.5))
            if j.get("evidence_ids"):
                wm.record_option_evidence(j["option"], j["evidence_ids"])

        # 10. Domain calculator
        calc_results = []
        if is_calculator_enabled(domain):
            for j in result.get("judgments", []):
                calc = verify_option_calculation(j)
                if calc.get("has_calc"):
                    calc_results.append(calc)

        # 11. Verifier
        verifier_trigger = (
            result.get("confidence", 1.0) < self._config.get("reasoning", {}).get("confidence_threshold", 0.72)
            or answer_format == "multi"
        )
        if self._config.get("reasoning", {}).get("verifier_enabled", True) and verifier_trigger:
            verifier_result = run_verifier(
                q, result.get("judgments", []), evidence_text, self.qwen,
                calc_results, "",
            )
            if verifier_result.keep_or_revise == "revise":
                result["answer"] = normalize_answer(verifier_result.revised_answer, answer_format)
                result["mode"] = "verified"
                wm.verifier_issues = verifier_result.issues

                # 12. Self-check
                if self._config.get("reasoning", {}).get("self_check_enabled", True):
                    sc = run_self_check(
                        q, result, verifier_result.issues, evidence_text, self.qwen, calc_results,
                    )
                    if sc.get("self_check_applied"):
                        result["answer"] = normalize_answer(str(sc.get("answer", "")), answer_format)
                        result["mode"] = "self_checked"
                        result["judgments"] = sc.get("judgments", result["judgments"])

        # 13. Post-processing
        post_result = post_process_answer(
            raw_answer=result["answer"],
            raw_judgments=result.get("judgments", []),
            question=q.question,
            options=q.options,
            answer_format=answer_format,
            evidence_text=evidence_text,
            qwen_client=self.qwen,
        )
        result["answer"] = post_result["answer"]

        if post_result.get("needs_revision") and result["mode"] not in ("verified", "self_checked"):
            if self._config.get("reasoning", {}).get("verifier_enabled", True):
                verifier_result = run_verifier(
                    q, result.get("judgments", []), evidence_text, self.qwen,
                    calc_results, "",
                )
                if verifier_result.keep_or_revise == "revise":
                    result["answer"] = normalize_answer(verifier_result.revised_answer, answer_format)
                    result["mode"] = "post_verified"

        # 14. Token tracking
        prompt_tokens = result.get("prompt_tokens", 0)
        completion_tokens = result.get("completion_tokens", 0)
        total_tokens = prompt_tokens + completion_tokens
        self.budget_mgr.report_spent(total_tokens)
        self.total_tokens += total_tokens

        # 15. Session consolidation
        learned = ""
        for j in result.get("judgments", []):
            if j.get("verdict") == "true":
                learned += f"{j.get('reason', '')}; "
        self.consolidation.add_result(q.doc_ids, q.question, result["answer"], learned[:200])

        for doc_id in q.doc_ids:
            if self.consolidation.should_consolidate(doc_id):
                self.consolidation.consolidate(doc_id, self.qwen)

        self.total_questions += 1

        return {
            "qid": qid,
            "answer": result["answer"],
            "mode": result.get("mode", "qwen_cot_judge"),
            "confidence": result.get("confidence", 0.5),
            "evidence_ids": [f"E{j+1}" for j in range(min(10, len(merged)))],
            "judgments": result.get("judgments", []),
            "reasoning_chain": result.get("reasoning_chain", ""),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "difficulty": difficulty,
            "facts_count": len(facts),
            "evidence_coverage": pack_stats.get("option_coverage_ratio", 0),
        }

    def answer_batch(
        self,
        questions: list[dict[str, Any]],
        progress_callback: Callable[[int, int, str], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Answer a batch of questions concurrently.

        Args:
            questions: List of question dicts.
            progress_callback: Optional ``callback(completed, total, qid)``
                called after each question finishes.

        Returns:
            List of result dicts in the same order as the input.
        """
        # Ensure singletons are initialized
        self._ensure_components()

        from agent.concurrency.worker_pool import ConcurrentProcessor

        max_workers = self._config.get("concurrency", {}).get("max_workers", 8)
        timeout = self._config.get("concurrency", {}).get("per_question_timeout", 300)

        processor = ConcurrentProcessor(
            config=self._config,
            index_path=self.index_path,
            max_workers=max_workers,
            per_question_timeout=timeout,
        )

        # Transfer shared state from the service into the processor
        processor.budget_mgr = self._budget_mgr
        processor.consolidation = self._consolidation
        processor.doc_memory = self._doc_memory

        def cb(completed: int, total: int) -> None:
            if progress_callback:
                # We don't know the qid here, pass empty
                progress_callback(completed, total, "")

        results = processor.process_all(questions, progress_callback=cb)

        # Update stats
        self.total_questions += len(results)
        for r in results:
            self.total_tokens += r.get("total_tokens", 0)

        return results

    def reset(self) -> None:
        """Reset session state for a fresh run."""
        from agent.memory.consolidation import reset_session_consolidation
        from agent.memory.doc_memory import _doc_memory as doc_mem_singleton
        import agent.memory.doc_memory as dm
        self.total_questions = 0
        self.total_tokens = 0
        self._consolidation = None
        self._doc_memory = None
        self._budget_mgr = None
        if hasattr(dm, '_doc_memory'):
            dm._doc_memory = None
        reset_session_consolidation()

    def get_stats(self) -> dict[str, Any]:
        """Get pipeline statistics."""
        return {
            "total_questions": self.total_questions,
            "total_tokens": self.total_tokens,
            "tokens_remaining": self.budget_mgr.remaining if self._budget_mgr else 5_000_000,
            "session_stats": self.consolidation.get_stats() if self._consolidation else {},
        }

    def _load_doc_summaries(self) -> None:
        """Load document summaries for first-question injection."""
        try:
            import sqlite3
            con = sqlite3.connect(self.index_path)
            cur = con.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='doc_cards'")
            if cur.fetchone():
                rows = cur.execute("SELECT doc_id, doc_summary FROM doc_cards WHERE doc_summary IS NOT NULL").fetchall()
                summaries = {row[0]: row[1] for row in rows if row[1]}
                from agent.memory.consolidation import SessionConsolidation
                SessionConsolidation.set_doc_summaries(summaries)
            con.close()
        except Exception:
            pass
        self._doc_summaries_loaded = True
