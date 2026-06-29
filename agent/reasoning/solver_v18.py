"""V18 求解器 — Token优化 + BoD救援。策略方向：Token效率。"""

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
from agent.retrieve.evidence_quality import rerank_by_quality
from agent.retrieve.option_retrieval import retrieve_option_candidates
from agent.schemas import AnswerResult, Question, TokenUsage


class V18TokenOptimizedSolver(V15EvidenceSolver):
    """V18: V15 pipeline with token-saving cuts.

    Inherits V15's solve() routing, TF debias, passthrough, and helpers.
    Only overrides _solve_multi_enhanced with a leaner pipeline.
    """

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
        # 创建更精简的选项压缩器（减少证据 chunks）
        self._lean_compressors: dict[str, object] = {}
        # 修复 ABLATION_FLAGS 覆盖：作为 V18 运行时，TF 去偏应开启
        if not self.enable_tf_debias:
            self.enable_tf_debias = True

    # ------------------------------------------------------------------
    # 覆盖：Token 优化的多选流水线
    # ------------------------------------------------------------------

    def _solve_multi_enhanced(self, question, v14_answer):
        """V18 lean pipeline: quality re-rank → single judge → tight cross-verify.

        Cuts vs V15:
        - No supplementary retrieval
        - No gap-filling retrieval
        - Cross-verify ONLY on verdict=None (not confidence_low/evidence_poor)
        - Leaner evidence compression (fewer chunks per option)
        """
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

            # === Step 1: Quality re-rank (keep — 0 token, high value) ===
            candidates = rerank_by_quality(
                option_text, base_candidates, domain=question.domain)

            # === 裁减：不做补充检索（每选项节省约 200 prompt tokens）===
            # === 裁减：不做缺口填补检索（每选项节省约 150 prompt tokens）===


            # === 步骤 2：精简证据压缩 ===
            evidence = self._lean_option_compressor(question.domain).compress(
                option_question, candidates)

            # === 步骤 3：单次 LLM 裁判 ===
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

            # === 步骤 4：严格交叉验证 — 仅在裁决为 None 时触发 ===
            # （V15 在 verdict_uncertain 或 confidence_low 或 evidence_poor 时触发 —
            #  这约占交叉验证调用的 40%。缩小到仅 verdict=None，
            #  可将交叉验证调用减少约 60%）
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
                    source=f"v18_refute_{option_key}",
                )
                if refute_candidates:
                    from agent.reasoning.prompts_cross_verify import (
                        build_refute_judge_messages,
                        build_arbitration_messages,
                    )
                    refute_merged = merge_unique_evidence(
                        candidates, refute_candidates)
                    evidence_b = self._lean_option_compressor(question.domain).compress(
                        option_question, refute_merged)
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
                        # BoD：仅救援 V14 已选的选项
                        # （防止证据薄弱时过度选择）
                        if option_key in set(v14_answer):
                            final = OptionVerdict(
                                option=option_key,
                                verdict=True,
                                confidence=0.35,
                                reason=f"BoD(V14): both judges uncertain. A: {verdict_a.reason}",
                            )
                            option_run["benefit_of_doubt"] = True
                        else:
                            final = verdict_a  # 保持不足状态，不强制纳入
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
                "strategy": "v18_token_optimized",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
                "option_runs": option_details,
                "verdicts": {k: v.to_dict() for k, v in verdicts.items()},
                "enhance_domains": list(self.enhance_domains),
            },
        )

    # ------------------------------------------------------------------
    # 精简压缩器（每选项更少的证据 chunks）
    # ------------------------------------------------------------------

    def _lean_option_compressor(self, domain: str):
        """Same as V15's _option_compressor but with reduced top_k."""
        if domain not in self._lean_compressors:
            from agent.compress.rule_filter import RuleEvidenceCompressor
            # 保持 max_chars 不变，但将 top_k 降至 6（V15 使用 8）
            self._lean_compressors[domain] = RuleEvidenceCompressor(
                max_chars=self.compressor.max_chars,
                top_k=min(6, self.compressor.top_k),
            )
        return self._lean_compressors[domain]
