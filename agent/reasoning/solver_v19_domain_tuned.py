"""V19 领域调优求解器 — 保险/合同特化。策略方向：多维融合。"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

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
)
from agent.retrieve.option_retrieval import retrieve_option_candidates
from agent.schemas import AnswerResult, Question, RetrievalResult, TokenUsage

# 条款交叉引用模式："详见第X条"、"按照第X条" 等
_CLAUSE_REF_PATTERN = re.compile(
    r"(?:详见|参见|按照|依据|根据|参照)\s*"
    r"(?:本(?:合同|协议|募集说明书)的?)?\s*"
    r"第[一二三四五六七八九十百千万\d]+条"
    r"(?:第[一二三四五六七八九十百千万\d]+款)?"
)

# 条款编号提取
_CLAUSE_NUM_PATTERN = re.compile(
    r"第[一二三四五六七八九十百千万\d]+条"
)


class V19DomainTunedSolver(V18TokenOptimizedSolver):
    """V18 pipeline + domain-specific enhancements for insurance and contracts.

    Only activates for insurance and financial_contracts domains.
    Other domains pass through to V18 unchanged.
    """

    # 保险章节分类体系（用于 chunk 标记）
    _INSURANCE_SECTIONS: dict[str, list[str]] = {
        "保险责任": ["保险责任", "保障范围", "我们保什么", "本公司承担", "保险范围"],
        "责任免除": ["责任免除", "除外责任", "我们不保", "免责条款", "不承担保险责任"],
        "保险金申请": ["保险金申请", "保险金给付", "如何申请", "理赔", "保险事故通知"],
        "现金价值": ["现金价值", "退保", "保单价值", "犹豫期", "解约"],
        "释义": ["释义", "名词解释", "定义"],
        "保险费": ["保险费", "保费缴纳", "交费", "宽限期"],
    }

    def __init__(
        self, retriever, compressor, llm, runtime, *,
        v14_results_path: str = "",
        conservative: bool = True,
        enhance_domains: str = "insurance,financial_contracts",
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
        self._section_tags: dict[str, str] = {}
        self._section_tags_loaded = False

    # ------------------------------------------------------------------
    # 章节标签加载（惰性）
    # ------------------------------------------------------------------

    def _load_section_tags(self) -> dict[str, str]:
        """Load section tags from preprocessed JSON file (lazy, cached)."""
        if self._section_tags_loaded:
            return self._section_tags

        tag_path = ROOT / "processed_data" / "section_tags.json"
        if tag_path.exists():
            with open(tag_path, encoding="utf-8") as f:
                self._section_tags = json.load(f)
        self._section_tags_loaded = True
        return self._section_tags

    # ------------------------------------------------------------------
    # 覆盖：领域调优的多选流水线
    # ------------------------------------------------------------------

    def _solve_multi_enhanced(self, question: Question, v14_answer: str) -> AnswerResult:
        """V18 pipeline + section-aware retrieval + domain-specific judge prompt."""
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

            # === 增强 3：章节感知检索 ===
            candidates = self._section_aware_retrieval(
                option_text, base_candidates, question, filter_doc_ids)

            # 质量重排序（V18）
            candidates = rerank_by_quality(
                option_text, candidates, domain=question.domain)

            # 精简证据压缩（V18）
            evidence = self._lean_option_compressor(question.domain).compress(
                option_question, candidates)

            # === 增强 3b：条款引用扩展 ===
            extra_chunks = self._expand_clause_references(
                evidence, question, filter_doc_ids)
            if extra_chunks:
                # 将额外 chunks 合并到证据中，供 LLM 裁判查看
                # 这些也将通过下方循环汇入 all_evidence
                evidence = list(evidence) + extra_chunks

            # === 增强 2：领域特定的裁判 prompt ===
            if question.domain == "insurance":
                from agent.reasoning.prompts_v19 import (
                    build_insurance_judge_messages,
                )
                judge_messages = build_insurance_judge_messages(
                    question, option_key, option_text, evidence)
            elif question.domain == "financial_contracts":
                from agent.reasoning.prompts_v19 import (
                    build_contracts_judge_messages,
                )
                judge_messages = build_contracts_judge_messages(
                    question, option_key, option_text, evidence)
            else:
                judge_messages = build_option_evidence_judgement_messages(
                    question, option_key, option_text, evidence)

            # 单次 LLM 裁判
            response_a = self.llm.chat(
                judge_messages,
                temperature=0.0, thinking_profile=verdict_profile,
            )
            total_usage.add(response_a.usage)
            verdict_a = parse_option_verdict(response_a.text, option_key)
            raw_responses.append(f"[Judge - {option_key}]: {response_a.text}")

            for item in evidence:
                if item.chunk_id not in seen_chunks:
                    all_evidence.append(item)
                    seen_chunks.add(item.chunk_id)

            # 交叉验证（V18 模式，未更改）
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
                    source=f"v19c_refute_{option_key}",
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
                                reason=f"BoD(V19-C): both judges uncertain. A: {verdict_a.reason}",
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
                "strategy": "v19_domain_tuned",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
                "option_runs": option_details,
                "verdicts": {k: v.to_dict() for k, v in verdicts.items()},
                "enhance_domains": list(self.enhance_domains),
            },
        )

    # ------------------------------------------------------------------
    # 增强 3：章节感知检索
    # ------------------------------------------------------------------

    def _section_aware_retrieval(
        self, option_text: str, base_candidates: list[RetrievalResult],
        question: Question, filter_doc_ids: set[str] | None,
    ) -> list[RetrievalResult]:
        """Boost retrieval for insurance chunks matching the option's section context.

        Detects which insurance section(s) the option text references,
        then adds section-keyword queries and weights matching chunks.
        """
        domain = question.domain
        if domain != "insurance":
            return base_candidates

        # 从选项文本中检测目标章节
        target_sections = []
        for section, keywords in self._INSURANCE_SECTIONS.items():
            for kw in keywords:
                if kw in option_text:
                    target_sections.append(section)
                    break

        if not target_sections:
            return base_candidates

        # 用章节关键词补充检索
        all_candidates = list(base_candidates)
        section_tags = self._load_section_tags()

        for section in target_sections:
            section_query = f"{section} {option_text[:80]}"
            section_hits = self.retriever.index.search(
                query=section_query, top_k=3,
                filter_doc_ids=filter_doc_ids,
                source=f"v19c_section_{section}",
            )
            # 对章节标签匹配的 chunks 加权
            for hit in section_hits:
                tagged_section = section_tags.get(hit.chunk_id, "")
                if tagged_section == section:
                    hit.score += 0.3
            all_candidates.extend(section_hits)

        return merge_unique_evidence(base_candidates, all_candidates)

    # ------------------------------------------------------------------
    # 增强 3b：条款引用链追踪
    # ------------------------------------------------------------------

    def _expand_clause_references(
        self, evidence: list, question: Question,
        filter_doc_ids: set[str] | None,
    ) -> list[RetrievalResult]:
        """For contracts: follow cross-references like '详见第X条'.

        When evidence text says '详见第十条', retrieve the clause
        definition for '第十条' as supplementary evidence.
        """
        if question.domain != "financial_contracts":
            return []

        extra_chunks: list[RetrievalResult] = []
        for item in evidence:
            text = item.evidence_text or ""
            refs = _CLAUSE_REF_PATTERN.findall(text)
            for ref in refs:
                clause_match = _CLAUSE_NUM_PATTERN.search(ref)
                if clause_match:
                    clause_hits = self.retriever.index.search(
                        query=clause_match.group(), top_k=2,
                        filter_doc_ids=filter_doc_ids,
                        source=f"v19c_clause_ref",
                    )
                    extra_chunks.extend(clause_hits)

        # 去重
        seen_ids = {e.chunk_id for e in evidence}
        return [c for c in extra_chunks if c.chunk_id not in seen_ids]
