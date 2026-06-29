"""V22 批量求解器 — TF直通 + 选择性领域。策略方向：批量判断。"""

from __future__ import annotations

from agent.reasoning.solver_v15_evidence import V15EvidenceSolver
from agent.reasoning.option_matrix import (
    OptionVerdict,
    parse_option_verdict,
    synthesize_answer,
)
from agent.reasoning.prompts_v22 import (
    build_ultra_compact_tf_messages,
)
from agent.reasoning.multi_logicrag import build_multi_option_question
from agent.retrieve.evidence_quality import rerank_by_quality
from agent.retrieve.option_retrieval import retrieve_option_candidates
from agent.schemas import AnswerResult, Question, TokenUsage


class V22BatchSolver(V15EvidenceSolver):
    """V22 批量求解器：TF/MCQ 直通 V14，多选题仅检查未选选项（只增不减）。"""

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
        self._lean_compressors: dict[str, object] = {}

    def solve(self, question):
        """求解入口：TF/MCQ 直通 V14，多选题仅对未选选项做精简裁判。"""
        v14_rec = self._v14_answers.get(question.qid)
        if v14_rec is None:
            return self._solve_basic(question)

        v14_answer = v14_rec.get("answer", "A")
        v14_confidence = float(v14_rec.get("confidence", 0.5) or 0.5)
        v14_metadata = v14_rec.get("metadata", {})

        # TF：直通（零 token）— 紧凑 TF 不可靠，V14 已足够好
        if question.answer_format == "tf":
            return self._passthrough(question, v14_answer, v14_confidence, v14_metadata)

        # MCQ：直通
        if question.answer_format == "mcq":
            return self._passthrough(question, v14_answer, v14_confidence, v14_metadata)

        # 多选：仅检查未选选项（只增不减）
        if question.answer_format == "multi":
            if question.domain in self.enhance_domains:
                result = self._solve_multi_addonly(question, v14_answer)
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
    # 只增不减的多选：仅裁判未选选项
    # ------------------------------------------------------------------

    def _solve_multi_addonly(self, question, v14_answer):
        """只对V14未选中的选项做精简裁判，只增不减。"""
        total_usage = TokenUsage()
        restrict = not self.runtime.a_board.use_doc_ids_as_hint_only
        filter_doc_ids = self.retriever._candidate_doc_filter(question, restrict)
        verdict_profile = self.llm.settings.thinking_profile_for_step(
            "multi_logicrag_option_verdict"
        )

        v14_selected = set(v14_answer)
        unselected = {
            k: v for k, v in question.options.items()
            if k not in v14_selected
        }

        # 如果所有选项已选中，无需添加
        if not unselected:
            return self._passthrough_with_answer(question, v14_answer)

        # 检索所有选项的候选项
        option_candidates = retrieve_option_candidates(
            self.retriever.index, question, filter_doc_ids=filter_doc_ids,
            top_k_per_query=4,
            fused_top_k=6,
        )

        # 仅裁判未选选项
        verdicts: dict[str, OptionVerdict] = {}
        all_evidence = []
        seen_chunks = set()
        raw_responses = []

        # V14 已选选项：标记为 True（保留）
        for key in v14_selected:
            verdicts[key] = OptionVerdict(
                option=key, verdict=True, confidence=0.8,
                reason="保留V14选择", raw_response="",
            )

        # 用超紧凑 prompt 裁判未选选项
        for option_key, option_text in sorted(unselected.items()):
            option_question = build_multi_option_question(
                question, option_key, option_text)
            candidates = option_candidates.get(option_key, [])
            candidates = rerank_by_quality(option_text, candidates, domain=question.domain)

            # 超精简证据：2 chunks
            evidence = self._get_ultra_lean_compressor(question.domain).compress(
                option_question, candidates)

            # 超紧凑逐选项裁判
            from agent.reasoning.prompts import DOMAIN_ROLES, format_evidence
            role = DOMAIN_ROLES.get(question.domain, "你是金融长文本问答专家。")
            ev_text = format_evidence(evidence)
            user = (
                f"题:{question.question[:100]}\n"
                f"判断选项{option_key}:{option_text[:100]}\n"
                f"证据:\n{ev_text}\n"
                f'输出JSON:{{"option":"{option_key}","relation":"support|refute|insufficient","confidence":0.X,"reason":"≤20字"}}'
            )
            messages = [
                {"role": "system", "content": f"{role} 只依据证据判断。输出JSON。不编造。"},
                {"role": "user", "content": user},
            ]

            response = self.llm.chat(
                messages, temperature=0.0, thinking_profile=verdict_profile,
            )
            total_usage.add(response.usage)
            verdict = parse_option_verdict(response.text, option_key)
            raw_responses.append(f"[{option_key}]: {response.text}")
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
                "strategy": "v22_addonly",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
                "verdicts": {k: v.to_dict() for k, v in verdicts.items()},
                "enhance_domains": list(self.enhance_domains),
            },
        )

    def _passthrough_with_answer(self, question, v14_answer):
        """零token passthrough（已有答案的情况）。"""
        return self._passthrough(question, v14_answer, 0.5, {})

    def _get_ultra_lean_compressor(self, domain: str):
        """Ultra-lean: top_k=1 chunk per option (minimal evidence)。"""
        if domain not in self._lean_compressors:
            from agent.compress.rule_filter import RuleEvidenceCompressor
            self._lean_compressors[domain] = RuleEvidenceCompressor(
                max_chars=1200,
                top_k=1,
            )
        return self._lean_compressors[domain]
