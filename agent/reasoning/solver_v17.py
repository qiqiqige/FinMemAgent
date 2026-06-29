"""V17 求解器 — 跨文档覆盖 + 页面扩展。策略方向：检索优化。"""

from __future__ import annotations

from agent.reasoning.solver_v15_evidence import V15EvidenceSolver
from agent.reasoning.option_matrix import (
    OptionVerdict,
    parse_option_verdict,
    synthesize_answer,
)
from agent.reasoning.prompts import build_option_evidence_judgement_messages
from agent.reasoning.multi_logicrag import (
    build_multi_option_question,
    merge_unique_evidence,
)
from agent.retrieve.evidence_quality import rerank_by_quality, check_evidence_slots
from agent.retrieve.option_retrieval import retrieve_option_candidates
from agent.schemas import AnswerResult, Question, RetrievalResult, TokenUsage


class V17Solver(V15EvidenceSolver):
    """V17: V15 + cross-document coverage + page expansion + insurance light.

    Adds three targeted fixes to V15's proven pipeline:
    - Cross-document coverage: ensures all doc_ids have evidence chunks
    - Page-level expansion: pulls neighbor pages for top chunks
    - Insurance light: single-judge enhancement for insurance multi-select
    """

    def __init__(
        self, retriever, compressor, llm, runtime, *,
        v14_results_path: str = "",
        conservative: bool = True,
        enhance_domains: str = "financial_contracts,regulatory",
        enable_tf_debias: bool = False,
        # V17 flags
        enable_cross_doc_coverage: bool = True,
        enable_page_expansion: bool = True,
        enable_insurance_light: bool = True,
        **kwargs,
    ):
        # V17 在启用 insurance_light 时将保险加入 enhance_domains
        # 注意：不要对保险使用父类的 enhance_domains — 这会触发
        # 完整的 V15 流水线（补充 + 缺口填补 + 交叉验证），对保险来说代价太大。
        # 改为单独处理保险。
        super().__init__(
            retriever=retriever, compressor=compressor, llm=llm, runtime=runtime,
            v14_results_path=v14_results_path,
            conservative=conservative,
            enhance_domains=enhance_domains,  # FC+REG only — insurance handled separately
            enable_tf_debias=enable_tf_debias,
            **kwargs,
        )
        self.enable_cross_doc_coverage = enable_cross_doc_coverage
        self.enable_page_expansion = enable_page_expansion
        self.enable_insurance_light = enable_insurance_light

    # ------------------------------------------------------------------
    # 覆盖 solve() 以添加保险轻量路由
    # ------------------------------------------------------------------

    def solve(self, question):
        """求解入口：根据题型和领域路由到 TF 去偏、MCQ 直通、保险轻量或增强流水线。"""
        v14_rec = self._v14_answers.get(question.qid)
        if v14_rec is None:
            return self._solve_basic(question)

        v14_answer = v14_rec.get("answer", "A")
        v14_confidence = float(v14_rec.get("confidence", 0.5) or 0.5)
        v14_metadata = v14_rec.get("metadata", {})

        # TF 去偏路径（继承 V15）
        if (question.answer_format == "tf" and self.enable_tf_debias
                and question.domain in self._tf_debias_domains):
            return self._solve_tf_debiased(question, v14_answer)

        # MCQ：直通
        if question.answer_format == "mcq":
            return self._passthrough(question, v14_answer, v14_confidence, v14_metadata)

        # 多选题路由
        if question.answer_format == "multi":
            # 保险：轻量增强（V17-C）
            if question.domain == "insurance" and self.enable_insurance_light:
                result = self._solve_insurance_light(question, v14_answer)
                if self.conservative:
                    v14_set = set(v14_answer)
                    enhanced_set = set(result.answer)
                    missing = v14_set - enhanced_set
                    if missing:
                        result.answer = "".join(sorted(enhanced_set | v14_set))
                        result.metadata["conservative_restored"] = "".join(sorted(missing))
                return result
            # FC+REG：V15 流水线 + V17-A/B
            elif question.domain in self.enhance_domains:
                result = self._solve_multi_enhanced(question, v14_answer)
                if self.conservative:
                    v14_set = set(v14_answer)
                    enhanced_set = set(result.answer)
                    missing = v14_set - enhanced_set
                    if missing:
                        result.answer = "".join(sorted(enhanced_set | v14_set))
                        result.metadata["conservative_restored"] = "".join(sorted(missing))
                return result
            else:
                return self._passthrough(question, v14_answer, v14_confidence, v14_metadata)

        return self._passthrough(question, v14_answer, v14_confidence, v14_metadata)

    # ------------------------------------------------------------------
    # V17-C：保险轻量增强
    # ------------------------------------------------------------------

    def _solve_insurance_light(self, question, v14_answer):
        """Insurance: single judge + light cross-doc, NO supplementary/gap/cross-verify."""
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

        verdicts = {}
        all_evidence = []
        seen_chunks = set()
        raw_responses = []

        for option_key, option_text in sorted(question.options.items()):
            option_question = build_multi_option_question(
                question, option_key, option_text)
            candidates = option_candidates.get(option_key, [])

            # 质量重排序
            candidates = rerank_by_quality(option_text, candidates, domain=question.domain)

            # 跨文档覆盖（外科手术式：仅在证据被单一文档主导时触发）
            if self.enable_cross_doc_coverage and question.doc_ids:
                covered_docs = {c.doc_id for c in candidates[:5]}
                missing_docs = [d for d in question.doc_ids if d not in covered_docs]
                if missing_docs:
                    for doc_id in missing_docs[:2]:
                        doc_filter = {doc_id}
                        if filter_doc_ids:
                            doc_filter = doc_filter & filter_doc_ids
                        if doc_filter:
                            r = self.retriever.index.search(
                                query=option_text[:100],
                                top_k=3,
                                filter_doc_ids=doc_filter,
                                source=f"v17_ins_xdoc_{doc_id}",
                            )
                            candidates = merge_unique_evidence(candidates, r)

            # 页面扩展（轻量：仅 top-2 chunks）
            if self.enable_page_expansion:
                candidates = self._expand_page_neighbors(candidates)

            evidence = self._option_compressor(question.domain).compress(
                option_question, candidates,
            )

            # 单次裁判 — 保险不做交叉验证
            response = self.llm.chat(
                build_option_evidence_judgement_messages(
                    question, option_key, option_text, evidence,
                ),
                temperature=0.0, thinking_profile=verdict_profile,
            )
            total_usage.add(response.usage)
            verdict = parse_option_verdict(response.text, option_key)
            raw_responses.append(f"[InsJudge - {option_key}]: {response.text}")
            verdicts[option_key] = verdict

            for item in evidence:
                if item.chunk_id not in seen_chunks:
                    all_evidence.append(item)
                    seen_chunks.add(item.chunk_id)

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
                "strategy": "v17_insurance_light",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
                "verdicts": {k: v.to_dict() for k, v in verdicts.items()},
            },
        )

    # ------------------------------------------------------------------
    # V17-A：跨文档证据覆盖检查
    # ------------------------------------------------------------------

    def _check_doc_coverage(
        self,
        evidence: list[RetrievalResult],
        question: Question,
        filter_doc_ids: set[str] | None,
        option_text: str = "",
    ) -> list[RetrievalResult]:
        """Ensure evidence covers all candidate documents.

        If any doc_id in the question's doc_ids list has zero chunks in the
        current evidence, run targeted retrieval for just that document.
        """
        if not question.doc_ids:
            return list(evidence)

        covered_docs = {item.doc_id for item in evidence}
        required_docs = set(question.doc_ids)
        missing_docs = required_docs - covered_docs

        if not missing_docs:
            return list(evidence)

        # Targeted retrieval for missing documents
        extra: list[RetrievalResult] = []
        for doc_id in missing_docs:
            doc_filter = {doc_id}
            if filter_doc_ids:
                doc_filter = doc_filter & filter_doc_ids
            if not doc_filter:
                doc_filter = {doc_id} if doc_id in (filter_doc_ids or set()) else set()
            if not doc_filter:
                continue
            query = option_text[:100] if option_text else (question.question or "")[:200]
            r = self.retriever.index.search(
                query=query,
                top_k=max(3, self.retriever.top_k_per_query // 2),
                filter_doc_ids=doc_filter,
                source=f"v17_crossdoc_{doc_id}",
            )
            extra.extend(r)

        if extra:
            return merge_unique_evidence(evidence, extra)
        return list(evidence)

    # ------------------------------------------------------------------
    # V17-B：页面级邻居扩展
    # ------------------------------------------------------------------

    def _expand_page_neighbors(
        self,
        evidence: list[RetrievalResult],
    ) -> list[RetrievalResult]:
        """Expand evidence with chunks from neighbor pages.

        For top-3 chunks, pull all chunks from adjacent pages (prev-1, next-1)
        within the same document. This fixes page-off-by-one retrieval errors.
        """
        if not evidence:
            return []

        # 按质量排序（分数降序）
        sorted_ev = sorted(evidence, key=lambda e: e.score, reverse=True)

        seen_ids = {item.chunk_id for item in evidence}
        expanded = list(evidence)

        for i in range(min(3, len(sorted_ev))):
            chunk = sorted_ev[i]
            page = chunk.metadata.get("page") if chunk.metadata else None
            if page is None:
                continue
            doc_id = chunk.doc_id

            for delta in [-1, 1]:
                neighbor_page = int(page) + delta
                if neighbor_page < 1:
                    continue
                # 查找相邻页面的 chunks
                neighbor_ids = self.retriever.index.page_to_chunk_ids.get(
                    (doc_id, neighbor_page), []
                )
                for nid in neighbor_ids[:3]:  # 每个邻近页面最多 3 个 chunks
                    if nid not in seen_ids:
                        neighbor_chunk = self.retriever.index.chunk_by_id.get(nid)
                        if neighbor_chunk:
                            seen_ids.add(nid)
                            expanded.append(RetrievalResult(
                                chunk_id=neighbor_chunk.chunk_id,
                                doc_id=neighbor_chunk.doc_id,
                                domain=neighbor_chunk.domain,
                                score=chunk.score * 0.4,  # 邻近 chunk 给较低分数
                                source=f"{chunk.source}_page_neighbor",
                                query=chunk.query,
                                evidence_text=neighbor_chunk.text,
                                metadata={
                                    **(neighbor_chunk.metadata or {}),
                                    "is_page_neighbor": True,
                                    "anchor_chunk_id": chunk.chunk_id,
                                },
                            ))

        return expanded

    # ------------------------------------------------------------------
    # 覆盖：带 V17 扩展的增强多选
    # ------------------------------------------------------------------

    def _solve_multi_enhanced(self, question, v14_answer):
        """V15 pipeline + V17-A cross-doc coverage + V17-B page expansion."""
        total_usage = TokenUsage()
        restrict = not self.runtime.a_board.use_doc_ids_as_hint_only
        filter_doc_ids = self.retriever._candidate_doc_filter(question, restrict)
        verdict_profile = self.llm.settings.thinking_profile_for_step(
            "multi_logicrag_option_verdict"
        )

        # 保险轻量：跳过交叉验证（使用单裁判 + 保守合并）
        is_insurance = question.domain == "insurance"
        do_cross_verify = not is_insurance  # 保险：不做交叉验证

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
                question, option_key, option_text
            )
            base_candidates = option_candidates.get(option_key, [])

            # --- V15 步骤 1-3：增强证据流水线 ---
            quality_reranked = rerank_by_quality(
                option_text, base_candidates, domain=question.domain,
            )
            supp_candidates = self._supplementary_retrieval(
                question, option_key, option_text, filter_doc_ids,
            )
            merged = merge_unique_evidence(quality_reranked, supp_candidates)
            final_candidates = rerank_by_quality(
                option_text, merged, domain=question.domain,
            )

            # --- V17-A：跨文档覆盖检查（零 LLM token）---
            if self.enable_cross_doc_coverage:
                final_candidates = self._check_doc_coverage(
                    final_candidates, question, filter_doc_ids, option_text,
                )

            evidence = self._option_compressor(question.domain).compress(
                option_question, final_candidates,
            )

            # --- V17-B：页面级邻居扩展（零 LLM token）---
            if self.enable_page_expansion:
                evidence = self._expand_page_neighbors(evidence)

            # --- V15 步骤 4：证据槽覆盖检查 ---
            slots = check_evidence_slots(option_text, evidence, domain=question.domain)
            slot_total = len(slots) or 1
            covered_slots = sum(1 for v in slots.values() if v >= 0.5)
            slot_coverage = covered_slots / slot_total

            # --- V15 步骤 5：缺口填补 ---
            gaps_filled = 0
            if slot_coverage < 0.6:
                gap_candidates = self._gap_filling_retrieval(
                    question, option_key, option_text, slots, filter_doc_ids,
                )
                if gap_candidates:
                    merged2 = merge_unique_evidence(final_candidates, gap_candidates)
                    final_candidates = rerank_by_quality(
                        option_text, merged2, domain=question.domain,
                    )
                    evidence = self._option_compressor(question.domain).compress(
                        option_question, final_candidates,
                    )
                    slots = check_evidence_slots(option_text, evidence, domain=question.domain)
                    covered_slots = sum(1 for v in slots.values() if v >= 0.5)
                    slot_coverage = covered_slots / slot_total
                    gaps_filled = 1

            # --- V15 步骤 6：单次 LLM 裁判 ---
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

            # --- V15 步骤 7：条件交叉验证 ---
            # 保险：跳过交叉验证（V17-C）
            verdict_uncertain = verdict_a.verdict is None
            confidence_low = (verdict_a.confidence or 0.0) < 0.55
            evidence_poor = slot_coverage < 0.5

            option_run = {
                "option": option_key,
                "verdict_a": verdict_a.verdict,
                "confidence_a": verdict_a.confidence,
                "evidence_slots": slots,
                "slot_coverage": slot_coverage,
                "gaps_filled": gaps_filled,
                "cross_verified": False,
            }

            if (
                do_cross_verify
                and (verdict_uncertain or confidence_low or evidence_poor)
            ):
                option_run["cross_verify_trigger"] = (
                    "uncertain_verdict" if verdict_uncertain
                    else ("poor_evidence" if evidence_poor else "low_confidence")
                )
                refute_candidates = self.retriever.index.search(
                    f"{option_text} 例外 不适用 除外 但书 限制条件",
                    top_k=self.retriever.top_k_per_query,
                    filter_doc_ids=filter_doc_ids,
                    source=f"v17_refute_{option_key}",
                )
                if refute_candidates:
                    from agent.reasoning.prompts_cross_verify import (
                        build_refute_judge_messages,
                        build_arbitration_messages,
                    )
                    refute_merged = merge_unique_evidence(
                        final_candidates, refute_candidates,
                    )
                    evidence_b = self._option_compressor(question.domain).compress(
                        option_question, refute_merged,
                    )
                    response_b = self.llm.chat(
                        build_refute_judge_messages(
                            question, option_key, option_text, evidence_b,
                        ),
                        temperature=0.1, thinking_profile=verdict_profile,
                    )
                    total_usage.add(response_b.usage)
                    verdict_b = parse_option_verdict(response_b.text, option_key)
                    raw_responses.append(f"[Refute - {option_key}]: {response_b.text}")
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
                        vlabel = V15EvidenceSolver._verdict_label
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
                        raw_responses.append(f"[Arb - {option_key}]: {arb_response.text}")
                        final = parse_option_verdict(arb_response.text, option_key)
                        option_run["arbitrated"] = True
                    elif verdict_a.verdict is None and verdict_b.verdict is None:
                        # BoD 适用于 FC+REG，不适用于保险
                        if not is_insurance:
                            final = OptionVerdict(
                                option=option_key,
                                verdict=True,
                                confidence=0.35,
                                reason=f"Benefit of doubt: both judges uncertain. A: {verdict_a.reason}",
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
                "strategy": "v17" if not is_insurance else "v17_insurance_light",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
                "option_runs": option_details,
                "verdicts": {k: v.to_dict() for k, v in verdicts.items()},
                "enhance_domains": list(self.enhance_domains),
                "v17_flags": {
                    "cross_doc_coverage": self.enable_cross_doc_coverage,
                    "page_expansion": self.enable_page_expansion,
                    "insurance_light": self.enable_insurance_light,
                },
            },
        )
