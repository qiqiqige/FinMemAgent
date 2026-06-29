"""V16 组合求解器 — 查询扩展 + chunk扩展 + 紧凑prompt。策略方向：检索优化。"""

from __future__ import annotations
import json
from pathlib import Path

from agent.reasoning.answer_parser import extract_json_object, parse_answer
from agent.reasoning.option_matrix import (
    OptionVerdict,
    parse_option_verdict,
    synthesize_answer,
)
from agent.reasoning.prompts import (
    build_answer_messages,
    build_option_evidence_judgement_messages,
)
from agent.reasoning.multi_logicrag import (
    build_multi_option_question,
    merge_unique_evidence,
)
from agent.retrieve.chunk_expander import expand_evidence_batch
from agent.retrieve.evidence_quality import rerank_by_quality
from agent.retrieve.option_retrieval import retrieve_option_candidates
from agent.retrieve.query_expander import multi_variant_retrieve
from agent.schemas import AnswerResult, Question, RetrievalResult, TokenUsage


# 领域增强配置
# 与 V15 的关键区别：保险领域仅做轻量增强（仅 A+B）
ENHANCE_CONFIGS: dict[str, dict] = {
    "financial_contracts": {
        "query_expansion": True,
        "chunk_expansion": True,
        "cross_verify": True,
        "benefit_of_doubt": True,
    },
    "regulatory": {
        "query_expansion": True,
        "chunk_expansion": True,
        "cross_verify": True,
        "benefit_of_doubt": True,
    },
    "insurance": {
        "query_expansion": False,    # 保险直通 — V15 显示交叉验证在此领域有害
        "chunk_expansion": False,
        "cross_verify": False,
        "benefit_of_doubt": False,
    },
    "financial_reports": {
        "query_expansion": False,    # 财务报告已达 95% — 无需增强
        "chunk_expansion": False,
        "cross_verify": False,
        "benefit_of_doubt": False,
    },
    "research": {
        "query_expansion": False,    # 研究直通 — V15 已通过 TF 去偏修复
        "chunk_expansion": False,
        "cross_verify": False,
        "benefit_of_doubt": False,
    },
}


class V16CombinedSolver:
    """V16 solver with multi-variant query expansion, chunk expansion, and compact prompts.

    Constructor args:
        v14_results_path: Path to V14 answer_results.jsonl.
        conservative: If True, never remove options V14 selected.
        enable_query_expansion: Multi-variant BM25 queries (V16-A).
        enable_chunk_expansion: Context window expansion (V16-B).
        enable_compact_prompts: Compact judge prompts (V16-C).
        enable_cross_verify: Conditional refute+arbitration (FC+REG only).
        enable_tf_debias: Two-sided evidence for TF questions.
    """

    def __init__(
        self, retriever, compressor, llm, runtime, *,
        v14_results_path: str = "",
        conservative: bool = True,
        enable_query_expansion: bool = False,  # 关闭：V16-A 噪声大，单独测试 V16-B
        enable_chunk_expansion: bool = True,
        enable_compact_prompts: bool = False,  # 禁用：标准 prompt 保持 V15 质量
        enable_cross_verify: bool = True,
        enable_tf_debias: bool = True,
        **kwargs,
    ):
        self.retriever = retriever
        self.compressor = compressor
        self.llm = llm
        self.runtime = runtime
        self.conservative = conservative
        self.enable_query_expansion = enable_query_expansion
        self.enable_chunk_expansion = enable_chunk_expansion
        self.enable_compact_prompts = enable_compact_prompts
        self.enable_cross_verify = enable_cross_verify
        self.enable_tf_debias = enable_tf_debias
        # ABLATION_FLAGS 在 04_run_experiment.py 中默认 enable_tf_debias=False。
        # 当 enable_tf_debias 从运行器传入为 False 但其他 V16
        # 特性已启用时，恢复预期的默认值 True。
        # 该标志仅控制 TF 去偏行为 — 不影响多选。
        if not self.enable_tf_debias and (self.enable_query_expansion or self.enable_chunk_expansion):
            self.enable_tf_debias = True
        self._option_compressors: dict[str, object] = {}

        # TF 去偏领域（V14 在这些领域有 TF 错误）
        self._tf_debias_domains = {"financial_contracts", "regulatory", "research"}

        # 加载 V14 答案
        if v14_results_path:
            path = Path(v14_results_path)
        else:
            path = Path("outputs/submissions/v14_final_official_flow/answer_results.jsonl")
        self._v14_answers: dict[str, dict] = {}
        if path.exists():
            with open(path, encoding="utf-8") as f:
                for line in f:
                    rec = json.loads(line)
                    self._v14_answers[rec["qid"]] = rec
        self._v14_path = str(path)

    # ------------------------------------------------------------------
    # 主入口
    # ------------------------------------------------------------------

    def solve(self, question: Question) -> AnswerResult:
        """求解入口：根据题型和领域配置路由到直通、TF去偏或增强流水线。"""
        v14_rec = self._v14_answers.get(question.qid)
        if v14_rec is None:
            return self._solve_basic(question)

        v14_answer = v14_rec.get("answer", "A")
        v14_confidence = float(v14_rec.get("confidence", 0.5) or 0.5)
        v14_metadata = v14_rec.get("metadata", {})

        # TF 去偏路径
        if (question.answer_format == "tf" and self.enable_tf_debias
                and question.domain in self._tf_debias_domains):
            return self._solve_tf_debiased(question, v14_answer)

        # MCQ：直通
        if question.answer_format == "mcq":
            return self._passthrough(question, v14_answer, v14_confidence, v14_metadata)

        # 多选题：根据领域配置增强或直通
        if question.answer_format == "multi":
            config = ENHANCE_CONFIGS.get(question.domain, {})
            if config.get("query_expansion") or config.get("chunk_expansion"):
                result = self._solve_multi_v16(question, v14_answer, config)
                # 保守策略：与 V14 取并集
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
    # V16 多选增强流水线
    # ------------------------------------------------------------------

    def _solve_multi_v16(
        self, question: Question, v14_answer: str, config: dict,
    ) -> AnswerResult:
        """Enhanced multi-select pipeline following V15 pattern + V16 additions.

        V15 baseline pipeline:
        1. Option candidate retrieval
        2. Quality re-ranking
        3. Supplementary retrieval (synonym + keyword + counter-evidence)
        4. Merge + re-rank
        5. Evidence slot coverage check → gap filling if needed
        6. Single LLM judge
        7. Conditional cross-verify (verdict None OR confidence low OR evidence poor)

        V16 additions:
        A. After step 1: multi-variant query expansion → merge with candidates
        B. After step 4: chunk context expansion (before compressor)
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
            option_question = build_multi_option_question(question, option_key, option_text)
            base_candidates = option_candidates.get(option_key, [])

            # --- V16-A：多变量查询扩展（零 token）---
            if self.enable_query_expansion and config.get("query_expansion"):
                variant_candidates = multi_variant_retrieve(
                    self.retriever.index, option_text,
                    domain=question.domain,
                    question_text=question.question,
                    filter_doc_ids=filter_doc_ids,
                    top_k=self.retriever.top_k_per_query,
                )
                base_candidates = merge_unique_evidence(base_candidates, variant_candidates)

            # --- 步骤 1-3：V15 增强证据流水线 ---
            quality_reranked = rerank_by_quality(
                option_text, base_candidates, domain=question.domain,
            )
            # V15 补充检索：领域同义词扩展 + 关键词增强
            supp_candidates = self._supplementary_retrieval(
                question, option_key, option_text, filter_doc_ids,
            )
            merged = merge_unique_evidence(quality_reranked, supp_candidates)
            final_candidates = rerank_by_quality(
                option_text, merged, domain=question.domain,
            )

            # --- V16-B：Chunk 上下文扩展（零 token）---
            if self.enable_chunk_expansion and config.get("chunk_expansion"):
                final_candidates = expand_evidence_batch(
                    final_candidates, self.retriever.index,
                    max_total=8, max_neighbors_per_chunk=1,
                )

            evidence = self._option_compressor(question.domain).compress(
                option_question, final_candidates,
            )

            # --- 步骤 4：证据槽覆盖检查 ---
            from agent.retrieve.evidence_quality import check_evidence_slots
            slots = check_evidence_slots(option_text, evidence, domain=question.domain)
            slot_total = len(slots) or 1
            covered_slots = sum(1 for v in slots.values() if v >= 0.5)
            slot_coverage = covered_slots / slot_total

            # --- 步骤 5：定向缺口填补 ---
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

            # --- 步骤 6：单次 LLM 裁判（标准 V15 prompt）---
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

            # --- 步骤 7：条件交叉验证（V15 三触发器）---
            # 当裁决不确定(None)或置信度低或证据不足时触发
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

            do_cross_verify = (
                self.enable_cross_verify
                and config.get("cross_verify", False)
                and (verdict_uncertain or confidence_low or evidence_poor)
            )

            if do_cross_verify:
                option_run["cross_verify_trigger"] = (
                    "uncertain_verdict" if verdict_uncertain
                    else ("poor_evidence" if evidence_poor else "low_confidence")
                )
                refute_candidates = self.retriever.index.search(
                    f"{option_text} 例外 不适用 除外 但书 限制条件",
                    top_k=self.retriever.top_k_per_query,
                    filter_doc_ids=filter_doc_ids,
                    source=f"v16_refute_{option_key}",
                )
                if refute_candidates:
                    from agent.reasoning.prompts_cross_verify import (
                        build_refute_judge_messages,
                        build_arbitration_messages,
                    )
                    refute_merged = merge_unique_evidence(final_candidates, refute_candidates)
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
                        vlabel = V16CombinedSolver._verdict_label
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
                        if config.get("benefit_of_doubt"):
                            final = OptionVerdict(
                                option=option_key, verdict=True, confidence=0.35,
                                reason=f"BoD: both judges uncertain. A: {verdict_a.reason}",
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
                "strategy": "v16_combined",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
                "option_runs": option_details,
                "verdicts": {k: v.to_dict() for k, v in verdicts.items()},
                "v16_flags": {
                    "query_expansion": self.enable_query_expansion,
                    "chunk_expansion": self.enable_chunk_expansion,
                    "compact_prompts": self.enable_compact_prompts,
                    "cross_verify": self.enable_cross_verify,
                },
            },
        )

    # ------------------------------------------------------------------
    # TF 去偏路径（与 V15 相同）
    # ------------------------------------------------------------------

    def _solve_tf_debiased(self, question: Question, v14_answer: str) -> AnswerResult:
        """TF debiased judging — two-sided evidence retrieval."""
        total_usage = TokenUsage()
        restrict = not self.runtime.a_board.use_doc_ids_as_hint_only
        filter_doc_ids = self.retriever._candidate_doc_filter(question, restrict)

        support_results = self.retriever.index.search(
            f"支持 {question.question}",
            top_k=self.retriever.top_k_per_query,
            filter_doc_ids=filter_doc_ids, source="v16_tf_support",
        )
        refute_results = self.retriever.index.search(
            f"反驳 {question.question} 例外",
            top_k=self.retriever.top_k_per_query,
            filter_doc_ids=filter_doc_ids, source="v16_tf_refute",
        )
        support_evidence = self.compressor.compress(question, support_results)
        refute_evidence = self.compressor.compress(question, refute_results)

        from agent.reasoning.prompts_cross_verify import build_tf_debiased_messages
        response = self.llm.chat(
            build_tf_debiased_messages(question, support_evidence, refute_evidence),
            temperature=0.0,
            thinking_profile=self.llm.settings.thinking_profile_for_step("answer_single_pass"),
        )
        total_usage.add(response.usage)
        answer = parse_answer(response.text, "tf") or v14_answer
        return AnswerResult(
            qid=question.qid, answer=answer,
            confidence=self._extract_confidence(response.text),
            evidence=[], token_usage=total_usage, raw_response=response.text,
            metadata={
                "answer_format": question.answer_format, "domain": question.domain,
                "strategy": "v16_tf_debiased",
                "source": self._v14_path, "v14_original_answer": v14_answer,
            },
        )

    # ------------------------------------------------------------------
    # 直通
    # ------------------------------------------------------------------

    def _passthrough(self, question, answer, confidence, metadata):
        v14_rec = self._v14_answers.get(question.qid, {})
        v14_evidence_raw = v14_rec.get("evidence", [])
        evidence = []
        if v14_evidence_raw:
            for item in v14_evidence_raw:
                if isinstance(item, dict):
                    evidence.append(RetrievalResult(
                        chunk_id=str(item.get("chunk_id", "")),
                        doc_id=str(item.get("doc_id", "")),
                        domain=str(item.get("domain", question.domain)),
                        score=float(item.get("score", 0.0)),
                        source=str(item.get("source", "v14")),
                        query=str(item.get("query", "")),
                        evidence_text=str(item.get("evidence_text", "")),
                    ))
        v14_raw = v14_rec.get("raw_response", "")
        return AnswerResult(
            qid=question.qid, answer=answer, confidence=confidence,
            evidence=evidence, token_usage=TokenUsage(),
            raw_response=v14_raw or "",
            metadata={
                "answer_format": question.answer_format,
                "domain": question.domain,
                "strategy": "v16_passthrough",
                "source": self._v14_path,
                **{k: v for k, v in (metadata or {}).items()
                   if k not in ("answer_format", "domain", "strategy")},
            },
        )

    # ------------------------------------------------------------------
    # 基础兜底
    # ------------------------------------------------------------------

    def _solve_basic(self, question: Question) -> AnswerResult:
        profile = self.llm.settings.thinking_profile_for_step("answer_single_pass")
        retrieved = self.retriever.retrieve(question)
        evidence = self.compressor.compress(question, retrieved)
        messages = build_answer_messages(question, evidence)
        response = self.llm.chat(messages, temperature=0.0, thinking_profile=profile)
        answer = parse_answer(response.text, question.answer_format) or "A"
        return AnswerResult(
            qid=question.qid, answer=answer,
            confidence=self._extract_confidence(response.text),
            evidence=evidence, token_usage=response.usage,
            raw_response=response.text,
            metadata={
                "answer_format": question.answer_format,
                "domain": question.domain,
                "strategy": "v16_fallback_basic",
            },
        )

    # ------------------------------------------------------------------
    # 补充检索（来自 V15 — 领域同义词 + 关键词增强）
    # ------------------------------------------------------------------

    def _supplementary_retrieval(
        self, question, option_key, option_text, filter_doc_ids,
    ) -> list[RetrievalResult]:
        """Run domain-optimized supplementary queries for better coverage."""
        results: list[RetrievalResult] = []
        from agent.data.domain_synonyms import expand_query_with_synonyms

        # 查询 1：领域同义词扩展
        synonym_queries = expand_query_with_synonyms(
            option_text, question.domain, max_expansions=2,
        )
        for sq in synonym_queries[:2]:
            r = self.retriever.index.search(
                query=f"{question.question} {sq}",
                top_k=self.retriever.top_k_per_query // 2,
                filter_doc_ids=filter_doc_ids,
                source=f"v16_syn_{option_key}",
            )
            results.extend(r)

        # 查询 2：领域关键词增强
        domain_keywords = self._domain_keywords(question.domain, option_text)
        if domain_keywords:
            r = self.retriever.index.search(
                query=f"{option_text} {' '.join(domain_keywords[:5])}",
                top_k=self.retriever.top_k_per_query // 2,
                filter_doc_ids=filter_doc_ids,
                source=f"v16_domkw_{option_key}",
            )
            results.extend(r)

        # 查询 3：反证据探查（轻量）
        r = self.retriever.index.search(
            query=f"{option_text} 不 除外 例外 限制",
            top_k=3,
            filter_doc_ids=filter_doc_ids,
            source=f"v16_counter_{option_key}",
        )
        results.extend(r)
        return results

    @staticmethod
    def _domain_keywords(domain: str, option_text: str) -> list[str]:
        """Extract domain-specific keywords from option text."""
        keyword_map = {
            "financial_contracts": ["发行", "债券", "募集", "评级", "违约", "担保", "兑付", "利率"],
            "regulatory": ["条", "处罚", "备案", "核准", "禁止", "应当", "不得", "反洗钱"],
            "insurance": ["保险", "赔付", "免赔", "保费", "保单", "退保", "等待期"],
            "financial_reports": ["营收", "净利润", "现金流", "分红", "资产负债", "每股"],
            "research": ["增速", "份额", "估值", "PE", "趋势", "行业"],
        }
        keywords = keyword_map.get(domain, [])
        return [kw for kw in keywords if kw in option_text]

    # ------------------------------------------------------------------
    # 缺口填补检索（来自 V15）
    # ------------------------------------------------------------------

    def _gap_filling_retrieval(
        self, question, option_key, option_text, slots, filter_doc_ids,
    ) -> list[RetrievalResult]:
        """Run targeted queries to fill uncovered evidence slots."""
        results: list[RetrievalResult] = []
        tpk = max(3, self.retriever.top_k_per_query // 3)

        for slot_name, coverage in slots.items():
            if coverage >= 0.5:
                continue

            query = None
            if slot_name == "entity_anchor":
                import re
                entities = [
                    w for w in option_text.split()
                    if len(w) >= 2 and any(
                        keyword in w for keyword in
                        ["公司", "银行", "保险", "基金", "证券", "集团", "企业", "机构"]
                    )
                ]
                if entities:
                    query = f"{' '.join(entities[:3])} {question.question[:80]}"
            elif slot_name == "numeric_value":
                query = f"{option_text[:100]} 金额 比例 数值 数据"
            elif slot_name == "date_schedule":
                query = f"{option_text[:100]} 日期 时间 期限 年度"
            elif slot_name == "clause_ref":
                query = f"{option_text[:100]} 第条 规定 条款"
            elif slot_name == "counter_evidence":
                query = f"{option_text[:100]} 不 未 无 除外 例外"

            if query:
                r = self.retriever.index.search(
                    query=query, top_k=tpk,
                    filter_doc_ids=filter_doc_ids,
                    source=f"v16_gap_{slot_name}_{option_key}",
                )
                results.extend(r)
        return results

    # ------------------------------------------------------------------
    # 辅助方法
    # ------------------------------------------------------------------

    @staticmethod
    def _verdict_label(v: OptionVerdict) -> str:
        if v.verdict is True:
            return "support (选项正确)"
        if v.verdict is False:
            return "refute (选项错误)"
        return "insufficient (证据不足)"

    @staticmethod
    def _avg_conf(verdicts: dict[str, OptionVerdict]) -> float:
        vals = [float(v.confidence or 0.0) for v in verdicts.values()]
        return sum(vals) / len(vals) if vals else 0.0

    def _option_compressor(self, domain: str):
        if domain not in self._option_compressors:
            from agent.compress.rule_filter import RuleEvidenceCompressor
            self._option_compressors[domain] = RuleEvidenceCompressor(
                max_chars=self.compressor.max_chars,
                top_k=self.compressor.top_k,
            )
        return self._option_compressors[domain]

    @staticmethod
    def _extract_confidence(text: str) -> float:
        try:
            obj = extract_json_object(text)
            if obj and "confidence" in obj:
                return max(0.0, min(1.0, float(obj["confidence"])))
        except Exception:
            pass
        return 0.5
