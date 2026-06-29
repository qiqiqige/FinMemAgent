"""V14 增强求解器 — 确定性版面 + 布局索引。策略方向：检索精度基线。"""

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
from agent.reasoning.prompts_cross_verify import (
    build_arbitration_messages,
    build_refute_judge_messages,
)
from agent.reasoning.multi_logicrag import (
    build_multi_option_question,
    merge_unique_evidence,
)
from agent.retrieve.option_retrieval import retrieve_option_candidates
from agent.schemas import AnswerResult, Question, RetrievalResult, TokenUsage


class V14EnhancedSolver:
    """Loads V14's official answers and enhances low-confidence multi-select questions.

    Constructor args:
        confidence_threshold: Options with confidence below this trigger cross-verify.
        v14_results_path: Path to V14's answer_results.jsonl.
    """

    def __init__(
        self, retriever, compressor, llm, runtime, *,
        confidence_threshold: float = 0.7,
        refute_temperature: float = 0.1,
        v14_results_path: str = "",
        **kwargs,
    ):
        self.retriever = retriever
        self.compressor = compressor
        self.llm = llm
        self.runtime = runtime
        self.confidence_threshold = confidence_threshold
        self.refute_temperature = refute_temperature
        self._option_compressors: dict[str, object] = {}

        # 加载 V14 官方答案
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
        """求解入口：根据题型和领域路由到直通或交叉验证路径。"""
        # 获取 V14 官方答案
        v14_rec = self._v14_answers.get(question.qid)

        if v14_rec is None:
            return self._solve_basic(question)

        v14_answer = v14_rec.get("answer", "A")
        v14_confidence = float(v14_rec.get("confidence", 0.5) or 0.5)
        v14_metadata = v14_rec.get("metadata", {})

        # MCQ/TF：始终直通 V14
        if question.answer_format != "multi":
            return self._passthrough(question, v14_answer, v14_confidence, v14_metadata)

        # 领域门控：仅在 V14 薄弱领域运行交叉验证
        # V14 统计：financial_contracts=45%, regulatory=65% ← 需要增强
        #           financial_reports=95%, insurance=75%, research=80% ← 保留 V14
        ENHANCE_DOMAINS = {"financial_contracts", "regulatory"}

        if question.domain not in ENHANCE_DOMAINS:
            return self._passthrough(question, v14_answer, v14_confidence, v14_metadata)

        # 对薄弱领域的多选题运行完整交叉验证
        return self._solve_full_cross_verify(question, v14_answer)

    # ------------------------------------------------------------------
    # 完整交叉验证（V14 无逐选项数据时使用）
    # ------------------------------------------------------------------

    def _solve_full_cross_verify(self, question: Question, v14_answer: str) -> AnswerResult:
        """Run full per-option cross-verify when V14 metadata is insufficient."""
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

        for option_key, option_text in sorted(question.options.items()):
            option_question = build_multi_option_question(
                question, option_key, option_text
            )
            candidates = option_candidates.get(option_key, [])

            # 裁判 A：标准判断
            evidence_a = self._option_compressor(question.domain).compress(
                option_question, candidates
            )
            response_a = self.llm.chat(
                build_option_evidence_judgement_messages(
                    question, option_key, option_text, evidence_a
                ),
                temperature=0.0, thinking_profile=verdict_profile,
            )
            total_usage.add(response_a.usage)
            verdict_a = parse_option_verdict(response_a.text, option_key)

            # 裁判 B + 对有争议的选项进行仲裁
            is_uncertain = (
                (verdict_a.confidence or 0.0) < self.confidence_threshold
                or verdict_a.verdict is None
            )

            if is_uncertain:
                refute_candidates = self.retriever.index.search(
                    f"{option_text} 例外 不适用 除外 但书 限制条件",
                    top_k=self.retriever.top_k_per_query,
                    filter_doc_ids=filter_doc_ids,
                    source=f"v14_enhanced_full_refute_{option_key}",
                )
                if refute_candidates:
                    merged = merge_unique_evidence(candidates, refute_candidates)
                    evidence_b = self._option_compressor(question.domain).compress(
                        option_question, merged
                    )
                    response_b = self.llm.chat(
                        build_refute_judge_messages(
                            question, option_key, option_text, evidence_b
                        ),
                        temperature=self.refute_temperature,
                        thinking_profile=verdict_profile,
                    )
                    total_usage.add(response_b.usage)
                    verdict_b = parse_option_verdict(response_b.text, option_key)

                    if verdict_a.verdict != verdict_b.verdict:
                        merged_ev = list({
                            item.chunk_id: item
                            for item in evidence_a + evidence_b
                        }.values())
                        max_ev = (
                            self.runtime.a_board.max_option_candidates
                            + self.runtime.a_board.max_verifier_candidates_per_option
                        )
                        arb_response = self.llm.chat(
                            build_arbitration_messages(
                                question, option_key, option_text,
                                self._verdict_label(verdict_a), verdict_a.reason,
                                self._verdict_label(verdict_b), verdict_b.reason,
                                merged_ev[:max_ev],
                            ),
                            temperature=0.0, thinking_profile=verdict_profile,
                        )
                        total_usage.add(arb_response.usage)
                        verdicts[option_key] = parse_option_verdict(
                            arb_response.text, option_key
                        )
                    else:
                        verdicts[option_key] = verdict_a
                else:
                    verdicts[option_key] = verdict_a
            else:
                verdicts[option_key] = verdict_a

        new_answer = synthesize_answer(verdicts, "multi")
        return AnswerResult(
            qid=question.qid,
            answer=new_answer or v14_answer,
            confidence=self._avg_conf(verdicts),
            evidence=[],
            token_usage=total_usage,
            raw_response="",
            metadata={
                "answer_format": question.answer_format,
                "domain": question.domain,
                "strategy": "v14_enhanced_full_cross_verify",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
            },
        )

    # ------------------------------------------------------------------
    # 直通
    # ------------------------------------------------------------------

    def _passthrough(self, question, answer, confidence, metadata):
        return AnswerResult(
            qid=question.qid,
            answer=answer,
            confidence=confidence,
            evidence=[],
            token_usage=TokenUsage(),
            raw_response="",
            metadata={
                "answer_format": question.answer_format,
                "domain": question.domain,
                "strategy": "v14_enhanced_passthrough",
                "source": self._v14_path,
                **{k: v for k, v in (metadata or {}).items()
                   if k not in ("answer_format", "domain", "strategy")},
            },
        )

    # ------------------------------------------------------------------
    # 基础路径（V14 答案不可用时的兜底）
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
                "strategy": "v14_enhanced_fallback_basic",
            },
        )

    # ------------------------------------------------------------------
    # 对有争议选项的交叉验证
    # ------------------------------------------------------------------

    def _cross_verify_uncertain(
        self,
        question: Question,
        uncertain_keys: list[str],
        per_option: dict[str, dict],
        total_usage: TokenUsage,
    ) -> dict[str, OptionVerdict]:
        restrict = not self.runtime.a_board.use_doc_ids_as_hint_only
        filter_doc_ids = self.retriever._candidate_doc_filter(question, restrict)
        verdict_profile = self.llm.settings.thinking_profile_for_step(
            "multi_logicrag_option_verdict"
        )

        enhanced: dict[str, OptionVerdict] = {}

        for option_key in uncertain_keys:
            option_text = question.options.get(option_key, "")
            if not option_text:
                continue

            v14_data = per_option[option_key]
            v14_verdict_obj = OptionVerdict(
                option=option_key,
                verdict=v14_data.get("verdict"),
                confidence=float(v14_data.get("confidence", 0.0) or 0.0),
                reason=str(v14_data.get("reason", "")),
            )

            refute_query = f"{option_text} 例外 不适用 除外 但书 限制条件"
            refute_candidates = self.retriever.index.search(
                refute_query,
                top_k=self.retriever.top_k_per_query,
                filter_doc_ids=filter_doc_ids,
                source=f"v14_enhanced_refute_{option_key}",
            )

            if not refute_candidates:
                enhanced[option_key] = v14_verdict_obj
                continue

            option_question = build_multi_option_question(
                question, option_key, option_text
            )
            evidence_b = self._option_compressor(question.domain).compress(
                option_question, refute_candidates
            )

            response_b = self.llm.chat(
                build_refute_judge_messages(
                    question, option_key, option_text, evidence_b
                ),
                temperature=self.refute_temperature,
                thinking_profile=verdict_profile,
            )
            total_usage.add(response_b.usage)
            verdict_b = parse_option_verdict(response_b.text, option_key)

            if v14_verdict_obj.verdict != verdict_b.verdict:
                arb_response = self.llm.chat(
                    build_arbitration_messages(
                        question, option_key, option_text,
                        self._verdict_label(v14_verdict_obj),
                        v14_verdict_obj.reason,
                        self._verdict_label(verdict_b),
                        verdict_b.reason,
                        evidence_b,
                    ),
                    temperature=0.0,
                    thinking_profile=verdict_profile,
                )
                total_usage.add(arb_response.usage)
                enhanced[option_key] = parse_option_verdict(arb_response.text, option_key)
            else:
                enhanced[option_key] = v14_verdict_obj

        return enhanced

    # ------------------------------------------------------------------
    # 从 V14 元数据中解析逐选项裁决
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_per_option_verdicts(metadata: dict) -> dict[str, dict] | None:
        if not metadata:
            return None

        # 格式 1：声明中心式
        claim_relations = metadata.get("claim_relations")
        if claim_relations and isinstance(claim_relations, dict):
            result: dict[str, dict] = {}
            for key, v in claim_relations.items():
                rel = str(v.get("relation", "")).lower()
                verdict = (
                    True if rel == "support"
                    else (False if rel == "refute" else None)
                )
                result[key] = {
                    "verdict": verdict,
                    "confidence": float(v.get("confidence", 0.0) or 0.0),
                    "reason": str(v.get("reason", "")),
                }
            return result if result else None

        # 格式 2：多选项判断式
        option_judgements = metadata.get("option_judgements")
        if option_judgements and isinstance(option_judgements, list):
            result = {}
            for record in option_judgements:
                key = record.get("option", "")
                if not key:
                    continue
                result[key] = {
                    "verdict": record.get("verdict"),
                    "confidence": float(record.get("confidence", 0.0) or 0.0),
                    "reason": str(record.get("reasoning", "")),
                }
            return result if result else None

        return None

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
