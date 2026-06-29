"""V19 证据深化求解器 — 三层确定性增强。策略方向：多维融合。"""

from __future__ import annotations

import re

from agent.data.domain_synonyms import expand_query_with_synonyms
from agent.preprocess.chunkers import extract_dates, extract_numbers
from agent.reasoning.multi_logicrag import (
    build_multi_option_question,
    merge_unique_evidence,
)
from agent.reasoning.option_matrix import (
    OptionVerdict,
    parse_option_verdict,
    synthesize_answer,
)
from agent.reasoning.prompts import build_option_evidence_judgement_messages
from agent.reasoning.solver_v18 import V18TokenOptimizedSolver
from agent.retrieve.evidence_quality import (
    check_evidence_slots,
    rerank_by_quality,
)
from agent.retrieve.option_retrieval import retrieve_option_candidates
from agent.schemas import AnswerResult, Question, RetrievalResult, TokenUsage

# 条款引用模式："第X条"、"第X节" 等
_CLAUSE_PATTERN = re.compile(r"第[一二三四五六七八九十百千万\d]+[条款节章]")


class V19EvidenceDeepSolver(V18TokenOptimizedSolver):
    """V18 pipeline + 3-layer evidence enhancement (all deterministic, 0 extra LLM)."""

    def __init__(
        self, retriever, compressor, llm, runtime, *,
        v14_results_path: str = "",
        conservative: bool = True,
        enhance_domains: str = "financial_contracts,regulatory,insurance",
        enable_tf_debias: bool = False,
        **kwargs,
    ):
        super().__init__(
            retriever=retriever, compressor=compressor, llm=llm, runtime=runtime,
            v14_results_path=v14_results_path,
            conservative=conservative,
            enhance_domains=enhance_domains,
            enable_tf_debias=enable_tf_debias,
            **kwargs,
        )
        # 确保 TF 去偏已开启（V18 模式）
        if not self.enable_tf_debias:
            self.enable_tf_debias = True

    # ------------------------------------------------------------------
    # 覆盖：V18 多选 + 三层证据增强
    # ------------------------------------------------------------------

    def _solve_multi_enhanced(self, question: Question, v14_answer: str) -> AnswerResult:
        """V18 lean pipeline + 3-layer evidence enhancement before judging."""
        total_usage = TokenUsage()
        restrict = not self.runtime.a_board.use_doc_ids_as_hint_only
        filter_doc_ids = self.retriever._candidate_doc_filter(question, restrict)
        verdict_profile = self.llm.settings.thinking_profile_for_step(
            "multi_logicrag_option_verdict"
        )

        option_candidates = retrieve_option_candidates(
            self.retriever.index, question, filter_doc_ids=filter_doc_ids,
            top_k_per_query=self.retriever.top_k_per_query,
            fused_top_k=self.runtime.a_board.max_option_candidates,
        )

        verdicts: dict[str, OptionVerdict] = {}
        all_evidence: list = []
        seen_chunks: set[str] = set()
        raw_responses: list[str] = []
        option_details: list[dict] = []

        for option_key, option_text in sorted(question.options.items()):
            option_question = build_multi_option_question(
                question, option_key, option_text)
            base_candidates = option_candidates.get(option_key, [])

            # === 步骤 1：质量重排序（V18，保留）===
            candidates = rerank_by_quality(
                option_text, base_candidates, domain=question.domain)

            # === 新 第 1 层：精确值查找 ===
            precise_hits = self._precise_value_lookup(
                option_text, question, filter_doc_ids)
            if precise_hits:
                candidates = merge_unique_evidence(candidates, precise_hits)

            # === 步骤 2：精简证据压缩（V18）===
            evidence = self._lean_option_compressor(question.domain).compress(
                option_question, candidates)

            # === 新 第 2 层：证据槽门控 ===
            slots = check_evidence_slots(option_text, evidence, domain=question.domain)
            if self._any_slot_weak(slots):
                gap_queries = self._build_gap_queries(option_text, slots)
                gap_hits = self._execute_gap_retrieval(
                    gap_queries, question, filter_doc_ids)
                if gap_hits:
                    candidates = merge_unique_evidence(candidates, gap_hits)
                    evidence = self._lean_option_compressor(
                        question.domain).compress(option_question, candidates)

            # === 新 第 3 层：同义词桥接（轻量，仅合同和保险）===
            if question.domain in {"financial_contracts", "insurance"}:
                syn_queries = expand_query_with_synonyms(
                    option_text, question.domain, max_expansions=2)
                if syn_queries:
                    syn_hits = self._execute_synonym_retrieval(
                        syn_queries, question, filter_doc_ids)
                    if syn_hits:
                        candidates = merge_unique_evidence(candidates, syn_hits)
                        evidence = self._lean_option_compressor(
                            question.domain).compress(option_question, candidates)

            # === 步骤 3：单次 LLM 裁判（V18）===
            response_a = self.llm.chat(
                build_option_evidence_judgement_messages(
                    question, option_key, option_text, evidence,
                ),
                temperature=0.0, thinking_profile=verdict_profile,
            )
            total_usage.add(response_a.usage)
            verdict_a = parse_option_verdict(response_a.text, option_key)
            raw_responses.append(f"[Judge - {option_key}]: {response_a.text}")

            for item in evidence:
                if item.chunk_id not in seen_chunks:
                    all_evidence.append(item)
                    seen_chunks.add(item.chunk_id)

            # === 步骤 4：严格交叉验证（V18，未更改）===
            option_run = {
                "option": option_key,
                "verdict_a": verdict_a.verdict,
                "confidence_a": verdict_a.confidence,
                "cross_verified": False,
            }

            confidence_low = (verdict_a.confidence or 0.0) < 0.5
            do_cross_verify = verdict_a.verdict is None or confidence_low

            if do_cross_verify:
                option_run["cross_verify_trigger"] = "uncertain_verdict"
                refute_candidates = self.retriever.index.search(
                    f"{option_text} 例外 不适用 除外 但书 限制条件",
                    top_k=self.retriever.top_k_per_query,
                    filter_doc_ids=filter_doc_ids,
                    source=f"v19a_refute_{option_key}",
                )
                if refute_candidates:
                    from agent.reasoning.prompts_cross_verify import (
                        build_refute_judge_messages,
                        build_arbitration_messages,
                    )
                    refute_merged = merge_unique_evidence(
                        candidates, refute_candidates)
                    evidence_b = self._lean_option_compressor(
                        question.domain).compress(option_question, refute_merged)
                    response_b = self.llm.chat(
                        build_refute_judge_messages(
                            question, option_key, option_text, evidence_b,
                        ),
                        temperature=0.1, thinking_profile=verdict_profile,
                    )
                    total_usage.add(response_b.usage)
                    verdict_b = parse_option_verdict(response_b.text, option_key)
                    raw_responses.append(
                        f"[Refute - {option_key}]: {response_b.text}")
                    option_run["verdict_b"] = verdict_b.verdict
                    option_run["confidence_b"] = verdict_b.confidence

                    for item in evidence_b:
                        if item.chunk_id not in seen_chunks:
                            all_evidence.append(item)
                            seen_chunks.add(item.chunk_id)

                    if verdict_a.verdict != verdict_b.verdict:
                        merged_ev = list({
                            item.chunk_id: item
                            for item in evidence + evidence_b
                        }.values())
                        vlabel = type(self)._verdict_label
                        arb_response = self.llm.chat(
                            build_arbitration_messages(
                                question, option_key, option_text,
                                vlabel(verdict_a), verdict_a.reason,
                                vlabel(verdict_b), verdict_b.reason,
                                merged_ev,
                            ),
                            temperature=0.0, thinking_profile=verdict_profile,
                        )
                        total_usage.add(arb_response.usage)
                        raw_responses.append(
                            f"[Arb - {option_key}]: {arb_response.text}")
                        final = parse_option_verdict(arb_response.text, option_key)
                        option_run["arbitrated"] = True
                    elif verdict_a.verdict is None and verdict_b.verdict is None:
                        if option_key in set(v14_answer):
                            final = OptionVerdict(
                                option=option_key,
                                verdict=True,
                                confidence=0.35,
                                reason=f"BoD(V19-A): both judges uncertain. A: {verdict_a.reason}",
                            )
                            option_run["benefit_of_doubt"] = True
                        else:
                            final = verdict_a
                    else:
                        final = verdict_a
                    option_run["cross_verified"] = True
                else:
                    final = verdict_a
            else:
                final = verdict_a

            option_run["final_verdict"] = final.verdict
            option_run["final_confidence"] = final.confidence
            option_run["reason"] = final.reason
            option_details.append(option_run)
            verdicts[option_key] = final

        new_answer = synthesize_answer(verdicts, "multi")
        return AnswerResult(
            qid=question.qid,
            answer=new_answer or v14_answer,
            confidence=self._avg_conf(verdicts),
            evidence=all_evidence[:self.compressor.top_k],
            token_usage=total_usage,
            raw_response="\n---\n".join(raw_responses),
            metadata={
                "answer_format": question.answer_format,
                "domain": question.domain,
                "strategy": "v19_evidence_deep",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
                "option_runs": option_details,
                "verdicts": {k: v.to_dict() for k, v in verdicts.items()},
                "enhance_domains": list(self.enhance_domains),
            },
        )

    # ------------------------------------------------------------------
    # 第 1 层：精确值查找
    # ------------------------------------------------------------------

    def _precise_value_lookup(
        self, option_text: str, question: Question, filter_doc_ids: set[str] | None,
    ) -> list[RetrievalResult]:
        """Extract exact numbers/dates/clauses from option and do targeted BM25 search.

        Returns top-3 results per value, deduplicated.
        """
        results: list[RetrievalResult] = []

        # 数字（金额、百分比、数量）
        for num in extract_numbers(option_text):
            hits = self.retriever.index.search(
                query=num, top_k=3,
                filter_doc_ids=filter_doc_ids,
                source=f"v19a_precise_num",
            )
            results.extend(hits)

        # 日期
        for date in extract_dates(option_text):
            hits = self.retriever.index.search(
                query=date, top_k=3,
                filter_doc_ids=filter_doc_ids,
                source=f"v19a_precise_date",
            )
            results.extend(hits)

        # 条款引用
        for clause in _CLAUSE_PATTERN.findall(option_text):
            hits = self.retriever.index.search(
                query=clause, top_k=2,
                filter_doc_ids=filter_doc_ids,
                source=f"v19a_precise_clause",
            )
            results.extend(hits)

        return self._dedup_results(results)

    # ------------------------------------------------------------------
    # 第 2 层：证据槽门控
    # ------------------------------------------------------------------

    @staticmethod
    def _any_slot_weak(slots: dict[str, float]) -> bool:
        """Check if any critical evidence slot has coverage below threshold."""
        WEAK_THRESHOLD = 0.5
        critical_slots = ["entity_anchor", "numeric_value", "date_schedule", "clause_ref"]
        for key in critical_slots:
            if slots.get(key, 1.0) < WEAK_THRESHOLD:
                return True
        return False

    @staticmethod
    def _build_gap_queries(option_text: str, slots: dict[str, float]) -> list[str]:
        """Generate targeted queries for uncovered evidence slots."""
        queries: list[str] = []

        if slots.get("entity_anchor", 1.0) < 0.5:
            entities = re.findall(
                r"[一-鿿]{2,}(?:公司|银行|保险|基金|证券|集团|企业|机构)",
                option_text)
            for ent in entities[:3]:
                queries.append(ent)

        if slots.get("numeric_value", 1.0) < 0.5:
            for num in extract_numbers(option_text)[:3]:
                queries.append(num)

        if slots.get("clause_ref", 1.0) < 0.5:
            for clause in _CLAUSE_PATTERN.findall(option_text)[:2]:
                queries.append(clause)

        return queries[:5]

    def _execute_gap_retrieval(
        self, queries: list[str], question: Question, filter_doc_ids: set[str] | None,
    ) -> list[RetrievalResult]:
        """Run targeted BM25 searches for gap-filling queries."""
        results: list[RetrievalResult] = []
        for query in queries:
            hits = self.retriever.index.search(
                query=query, top_k=3,
                filter_doc_ids=filter_doc_ids,
                source="v19a_gap_fill",
            )
            results.extend(hits)
        return self._dedup_results(results)

    # ------------------------------------------------------------------
    # 第 3 层：同义词桥接
    # ------------------------------------------------------------------

    def _execute_synonym_retrieval(
        self, queries: list[str], question: Question, filter_doc_ids: set[str] | None,
    ) -> list[RetrievalResult]:
        """Run BM25 searches with synonym-expanded queries."""
        results: list[RetrievalResult] = []
        for query in queries[:2]:  # 每个选项最多 2 个同义词查询
            hits = self.retriever.index.search(
                query=f"{question.question[:60]} {query}",
                top_k=3,
                filter_doc_ids=filter_doc_ids,
                source="v19a_synonym",
            )
            results.extend(hits)
        return self._dedup_results(results)

    # ------------------------------------------------------------------
    # 辅助方法
    # ------------------------------------------------------------------

    @staticmethod
    def _dedup_results(results: list[RetrievalResult]) -> list[RetrievalResult]:
        """Deduplicate retrieval results by chunk_id, preserving order."""
        seen: set[str] = set()
        deduped: list[RetrievalResult] = []
        for r in results:
            if r.chunk_id not in seen:
                seen.add(r.chunk_id)
                deduped.append(r)
        return deduped
