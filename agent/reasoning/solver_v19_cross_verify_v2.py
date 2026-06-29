"""V19 交叉验证V2求解器。策略方向：多维融合。
"""

from __future__ import annotations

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
    rerank_by_quality,
    score_chunk_quality,
)
from agent.retrieve.option_retrieval import retrieve_option_candidates
from agent.schemas import AnswerResult, Question, TokenUsage


class V19CrossVerifyV2Solver(V18TokenOptimizedSolver):
    """V18 pipeline + quality-gated cross-verify with MCQ/TF support and BoD guard."""

    # 领域特定的反驳查询模式（改进 4）
    _DOMAIN_REFUTE_PATTERNS = {
        "insurance": "除外责任 不保 免赔 不予给付 不承担",
        "financial_contracts": "违约 提前到期 不承担 免责 终止",
        "regulatory": "不适用 豁免 例外情形 但书 除外",
        "financial_reports": "下降 减少 亏损 下滑 不确定",
        "research": "风险 挑战 低于 不及 不确定 下行",
    }

    def __init__(
        self, retriever, compressor, llm, runtime, *,
        v14_results_path: str = "",
        conservative: bool = True,
        enhance_domains: str = "financial_contracts,regulatory",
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
        if not self.enable_tf_debias:
            self.enable_tf_debias = True

    # ------------------------------------------------------------------
    # 改进 1：证据质量门控的交叉验证触发器
    # ------------------------------------------------------------------

    def _should_cross_verify(
        self, verdict_a: OptionVerdict, evidence: list, domain: str,
        option_text: str,
    ) -> tuple[bool, str]:
        """Decide whether to cross-verify based on evidence quality, not just confidence.

        Returns (should_trigger, reason_string).
        """
        # 当裁决为 None（裁判无法决定）时始终做交叉验证
        if verdict_a.verdict is None:
            return True, "null_verdict"

        # 计算平均证据质量
        qual_scores = [score_chunk_quality(option_text, e, domain) for e in evidence]
        avg_quality = sum(qual_scores) / max(1, len(qual_scores))

        # 强证据 + 中等置信度 → 信任裁判
        # （即使是偏低的置信度也可能是模型在谨慎行事）
        if avg_quality >= 2.0 and (verdict_a.confidence or 0) >= 0.3:
            return False, f"high_quality_evidence({avg_quality:.1f})"

        # 弱证据 + 不高置信度 → 真正的不确定性，交叉验证
        if avg_quality < 1.5 and (verdict_a.confidence or 0) < 0.6:
            return True, f"weak_evidence({avg_quality:.1f})"

        # 兜底：置信度低于 0.4
        if (verdict_a.confidence or 0) < 0.4:
            return True, "low_confidence"

        return False, "confident"

    # ------------------------------------------------------------------
    # 改进 4：领域特定的反驳查询
    # ------------------------------------------------------------------

    def _domain_refute_query(self, option_text: str, domain: str) -> str:
        """Build a domain-aware refute query for cross-verification."""
        patterns = self._DOMAIN_REFUTE_PATTERNS.get(domain, "例外 不适用 除外 但书")
        return f"{option_text} {patterns}"

    # ------------------------------------------------------------------
    # 改进 3：带反证据守卫的 BoD
    # ------------------------------------------------------------------

    def _apply_bod_with_guard(
        self, option_key: str, v14_answer: str, verdict_a: OptionVerdict,
        verdict_b: OptionVerdict, question: Question,
        filter_doc_ids: set[str] | None,
    ) -> OptionVerdict:
        """Apply benefit-of-doubt only if no strong counter-evidence exists.

        V18: BoD when V14 selected AND both judges uncertain.
        V19-B: ADD counter-evidence check before granting BoD.
        """
        # 基本条件：V14 必须已选中此选项
        if option_key not in set(v14_answer):
            return verdict_a

        # 反证据检查
        option_text = question.options.get(option_key, "")
        counter_query = f"{option_text} 不支持 不成立 错误 矛盾"
        counter_hits = self.retriever.index.search(
            counter_query, top_k=3,
            filter_doc_ids=filter_doc_ids,
            source=f"v19b_bod_counter_{option_key}",
        )

        if counter_hits:
            # 评估反证据强度
            counter_qualities = [
                score_chunk_quality(option_text, h, question.domain)
                for h in counter_hits
            ]
            if max(counter_qualities) > 2.0:
                # 强反证据 → 拒绝 BoD
                return verdict_a

        # BoD 通过守卫检查
        return OptionVerdict(
            option=option_key,
            verdict=True,
            confidence=0.35,
            reason=f"BoD(V19-B): both judges uncertain, no strong counter-evidence. "
                   f"A: {verdict_a.reason}",
        )

    # ------------------------------------------------------------------
    # 覆盖：质量门控的多选交叉验证
    # ------------------------------------------------------------------

    def _solve_multi_enhanced(self, question: Question, v14_answer: str) -> AnswerResult:
        """V18 multi-select pipeline with quality-gated cross-verify and BoD guard."""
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

            # 质量重排序（V18）
            candidates = rerank_by_quality(
                option_text, base_candidates, domain=question.domain)

            # 精简证据压缩（V18）
            evidence = self._lean_option_compressor(question.domain).compress(
                option_question, candidates)

            # 单次 LLM 裁判（V18）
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

            # === 新：质量门控交叉验证触发器（改进 1）===
            option_run = {
                "option": option_key,
                "verdict_a": verdict_a.verdict,
                "confidence_a": verdict_a.confidence,
                "cross_verified": False,
            }

            do_cv, cv_reason = self._should_cross_verify(
                verdict_a, evidence, question.domain, option_text)

            if do_cv:
                option_run["cross_verify_trigger"] = cv_reason

                # 领域特定的反驳查询（改进 4）
                refute_query = self._domain_refute_query(
                    option_text, question.domain)
                refute_candidates = self.retriever.index.search(
                    refute_query,
                    top_k=self.retriever.top_k_per_query,
                    filter_doc_ids=filter_doc_ids,
                    source=f"v19b_refute_{option_key}",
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
                        # === 新：带守卫的 BoD（改进 3）===
                        final = self._apply_bod_with_guard(
                            option_key, v14_answer, verdict_a, verdict_b,
                            question, filter_doc_ids,
                        )
                        if final.verdict is True and (
                            option_run.get("benefit_of_doubt") is None
                        ):
                            # 检查 BoD 是否实际被授予
                            if "BoD" in (final.reason or ""):
                                option_run["benefit_of_doubt"] = True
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
                "strategy": "v19_cross_verify_v2",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
                "option_runs": option_details,
                "verdicts": {k: v.to_dict() for k, v in verdicts.items()},
                "enhance_domains": list(self.enhance_domains),
            },
        )

    # ------------------------------------------------------------------
    # 改进 2：MCQ 交叉验证（轻量）
    # ------------------------------------------------------------------

    def _solve_mcq_enhanced(self, question: Question, v14_answer: str,
                            v14_confidence: float = 0.5) -> AnswerResult:
        """MCQ with lightweight cross-verify when answer differs from V14.

        Only triggered when the single-judge answer differs from V14,
        indicating potential uncertainty. Uses a quick refute check
        on the selected option.
        """
        # 运行增强 MCQ：带质量重排序的重新判断
        total_usage = TokenUsage()
        restrict = not self.runtime.a_board.use_doc_ids_as_hint_only
        filter_doc_ids = self.retriever._candidate_doc_filter(question, restrict)
        verdict_profile = self.llm.settings.thinking_profile_for_step(
            "multi_logicrag_option_verdict"
        )

        # 检索所有选项的证据
        option_candidates = retrieve_option_candidates(
            self.retriever.index, question, filter_doc_ids=filter_doc_ids,
            top_k_per_query=self.retriever.top_k_per_query,
            fused_top_k=self.runtime.a_board.max_option_candidates,
        )

        best_option = None
        best_score = -1.0
        all_raw = []

        for option_key, option_text in sorted(question.options.items()):
            candidates = rerank_by_quality(
                option_text, option_candidates.get(option_key, []),
                domain=question.domain,
            )
            option_question = build_multi_option_question(
                question, option_key, option_text)
            evidence = self._lean_option_compressor(question.domain).compress(
                option_question, candidates)

            response = self.llm.chat(
                build_option_evidence_judgement_messages(
                    question, option_key, option_text, evidence,
                ),
                temperature=0.0, thinking_profile=verdict_profile,
            )
            total_usage.add(response.usage)
            verdict = parse_option_verdict(response.text, option_key)
            all_raw.append(f"[MCQ Judge - {option_key}]: {response.text}")

            # 评分：裁决为真 + 置信度
            score = (1.0 if verdict.verdict else 0.0) + (verdict.confidence or 0.0)
            if score > best_score:
                best_score = score
                best_option = option_key

        new_answer = best_option or v14_answer

        # 轻量交叉验证：如果答案与 V14 不同，做一次反驳检查
        if new_answer != v14_answer:
            option_text = question.options.get(new_answer, "")
            refute_query = self._domain_refute_query(
                option_text, question.domain)
            refute_hits = self.retriever.index.search(
                refute_query, top_k=3, filter_doc_ids=filter_doc_ids,
                source=f"v19b_mcq_refute_{new_answer}",
            )
            if refute_hits:
                from agent.reasoning.prompts_cross_verify import (
                    build_refute_judge_messages,
                )
                refute_evidence = self._lean_option_compressor(
                    question.domain).compress(
                    build_multi_option_question(question, new_answer, option_text),
                    refute_hits,
                )
                refute_resp = self.llm.chat(
                    build_refute_judge_messages(
                        question, new_answer, option_text, refute_evidence,
                    ),
                    temperature=0.1, thinking_profile=verdict_profile,
                )
                total_usage.add(refute_resp.usage)
                refute_v = parse_option_verdict(refute_resp.text, new_answer)
                all_raw.append(f"[MCQ Refute - {new_answer}]: {refute_resp.text}")

                # 如果反驳裁判发现明显矛盾，回退到 V14
                if refute_v.verdict is False and (refute_v.confidence or 0) > 0.6:
                    new_answer = v14_answer

        return AnswerResult(
            qid=question.qid,
            answer=new_answer,
            confidence=v14_confidence,
            evidence=[],
            token_usage=total_usage,
            raw_response="\n---\n".join(all_raw),
            metadata={
                "answer_format": question.answer_format,
                "domain": question.domain,
                "strategy": "v19_cross_verify_v2_mcq",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
                "mcq_enhanced": True,
                "mcq_reverted": new_answer == v14_answer and new_answer != best_option,
            },
        )

    # ------------------------------------------------------------------
    # 覆盖 solve() 以将 MCQ 路由到增强路径
    # ------------------------------------------------------------------

    def solve(self, question: Question) -> AnswerResult:
        """Route MCQ and multi to enhanced paths, TF to debiased, others passthrough."""
        v14_rec = self._v14_answers.get(question.qid)
        if v14_rec is None:
            return self._solve_basic(question)

        v14_answer = v14_rec.get("answer", "A")
        v14_confidence = float(v14_rec.get("confidence", 0.5) or 0.5)
        v14_metadata = v14_rec.get("metadata", {})

        # TF debiased path
        if (question.answer_format == "tf" and self.enable_tf_debias
                and question.domain in self._tf_debias_domains):
            return self._solve_tf_enhanced(question, v14_answer)

        # MCQ: enhanced path (Improvement 2)
        if question.answer_format == "mcq":
            return self._solve_mcq_enhanced(question, v14_answer, v14_confidence)

        # Multi-select: enhanced evidence pipeline
        if question.answer_format == "multi":
            if question.domain in self.enhance_domains:
                result = self._solve_multi_enhanced(question, v14_answer)
                if self.conservative:
                    v14_set = set(v14_answer)
                    enhanced_set = set(result.answer)
                    missing = v14_set - enhanced_set
                    if missing:
                        result.answer = "".join(sorted(enhanced_set | v14_set))
                        result.metadata["conservative_restored"] = "".join(
                            sorted(missing))
                return result
            else:
                return self._passthrough(
                    question, v14_answer, v14_confidence, v14_metadata)

        return self._passthrough(question, v14_answer, v14_confidence, v14_metadata)

    # ------------------------------------------------------------------
    # TF 增强：双向证据（继承 V15 模式，已改进）
    # ------------------------------------------------------------------

    def _solve_tf_enhanced(self, question: Question, v14_answer: str) -> AnswerResult:
        """TF with dual-direction evidence comparison (same as V15 TF debias)."""
        total_usage = TokenUsage()
        restrict = not self.runtime.a_board.use_doc_ids_as_hint_only
        filter_doc_ids = self.retriever._candidate_doc_filter(question, restrict)

        support_query = f"支持 {question.question}"
        refute_query = f"反驳 {question.question} 例外"

        support_results = self.retriever.index.search(
            support_query, top_k=self.retriever.top_k_per_query,
            filter_doc_ids=filter_doc_ids, source="v19b_tf_support",
        )
        refute_results = self.retriever.index.search(
            refute_query, top_k=self.retriever.top_k_per_query,
            filter_doc_ids=filter_doc_ids, source="v19b_tf_refute",
        )
        support_evidence = self.compressor.compress(question, support_results)
        refute_evidence = self.compressor.compress(question, refute_results)

        from agent.reasoning.prompts_cross_verify import build_tf_debiased_messages
        from agent.reasoning.answer_parser import parse_answer
        response = self.llm.chat(
            build_tf_debiased_messages(question, support_evidence, refute_evidence),
            temperature=0.0,
            thinking_profile=self.llm.settings.thinking_profile_for_step(
                "answer_single_pass"),
        )
        total_usage.add(response.usage)
        answer = parse_answer(response.text, "tf") or v14_answer
        confidence = type(self)._extract_confidence(response.text)

        return AnswerResult(
            qid=question.qid, answer=answer, confidence=confidence,
            evidence=(support_evidence[:4] + refute_evidence[:4]),
            token_usage=total_usage, raw_response=response.text,
            metadata={
                "answer_format": question.answer_format,
                "domain": question.domain,
                "strategy": "v19_cross_verify_v2_tf",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
            },
        )
