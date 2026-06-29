"""V15 证据求解器 — 证据深化实验。策略方向：检索优化。"""

from __future__ import annotations

import json
from pathlib import Path

from agent.reasoning.option_matrix import OptionVerdict
from agent.schemas import AnswerResult, Question, TokenUsage


class V15EvidenceSolver:
    """V15 证据增强求解器的基类 stub。

    提供 V14 答案加载、passthrough、TF debias 域等共享基础能力。
    具体求解逻辑由子类（V17/V18/V22）的 solve() 实现。
    """

    # TF debias 适用的领域
    _tf_debias_domains: set[str] = {
        "financial_contracts",
        "regulatory",
        "research",
    }

    def __init__(
        self, retriever, compressor, llm, runtime, *,
        v14_results_path: str = "",
        conservative: bool = True,
        enhance_domains: str = "financial_contracts,regulatory",
        enable_tf_debias: bool = False,
        **kwargs,
    ):
        self.retriever = retriever
        self.compressor = compressor
        self.llm = llm
        self.runtime = runtime
        self.conservative = conservative
        self.enhance_domains = {d.strip() for d in enhance_domains.split(",") if d.strip()}
        self.enable_tf_debias = enable_tf_debias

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

        # 逐选项压缩器缓存
        self._option_compressors: dict[str, object] = {}

    # ------------------------------------------------------------------
    # 共享方法
    # ------------------------------------------------------------------

    def _passthrough(
        self, question: Question, v14_answer: str,
        v14_confidence: float = 0.5, v14_metadata: dict | None = None,
    ) -> AnswerResult:
        """直接返回 V14 答案，零额外 token。"""
        return AnswerResult(
            qid=question.qid,
            answer=v14_answer,
            confidence=v14_confidence,
            evidence=[],
            token_usage=TokenUsage(),
            raw_response="",
            metadata={
                "answer_format": question.answer_format,
                "domain": question.domain,
                "strategy": "passthrough_v14",
                "source": self._v14_path,
                "v14_original_answer": v14_answer,
                **(v14_metadata or {}),
            },
        )

    def _solve_basic(self, question: Question) -> AnswerResult:
        """无 V14 答案时的兜底：基础检索 + 作答。"""
        from agent.reasoning.prompts import build_answer_messages
        from agent.reasoning.answer_parser import parse_answer
        from agent.retrieve.targets import question_with_options

        retrieved = self.retriever.retrieve(question)
        evidence = self.compressor.compress(question, retrieved)
        response = self.llm.chat(
            build_answer_messages(question, evidence),
            temperature=0.0,
            thinking_profile=self.llm.settings.thinking_profile_for_step("answer_single_pass"),
        )
        answer = parse_answer(response.text, question.answer_format)
        return AnswerResult(
            qid=question.qid,
            answer=answer or "A",
            confidence=0.5,
            evidence=evidence,
            token_usage=response.usage,
            raw_response=response.text,
            metadata={
                "answer_format": question.answer_format,
                "domain": question.domain,
                "strategy": "v15_basic_fallback",
            },
        )

    def _avg_conf(self, verdicts: dict[str, OptionVerdict]) -> float:
        """计算选项裁决的平均置信度。"""
        if not verdicts:
            return 0.0
        return sum(v.confidence for v in verdicts.values()) / len(verdicts)

    @staticmethod
    def _verdict_label(verdict: OptionVerdict) -> str:
        """裁决标签：用于跨验证 prompt 中的可读文本。"""
        if verdict.verdict is True:
            return "support"
        elif verdict.verdict is False:
            return "refute"
        return "insufficient"

    def _option_compressor(self, domain: str):
        """获取领域级别的逐选项证据压缩器。"""
        if domain not in self._option_compressors:
            from agent.compress.rule_filter import RuleEvidenceCompressor
            self._option_compressors[domain] = RuleEvidenceCompressor(
                max_chars=self.compressor.max_chars,
                top_k=self.compressor.top_k,
            )
        return self._option_compressors[domain]

    def solve(self, question: Question) -> AnswerResult:
        """默认求解入口 — 子类必须覆盖。"""
        raise NotImplementedError("Subclass must implement solve()")
