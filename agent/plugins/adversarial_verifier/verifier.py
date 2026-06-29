"""对抗性验证主编排器。

Main orchestrator for adversarial verification.
Reads V14 answer_results.jsonl, applies risk-triggered two-stage adversarial
review, resolves final answers, and writes verified results to an isolated
experiment directory.
"""

from __future__ import annotations

from pathlib import Path

from agent.data.questions import load_questions
from agent.io.jsonl import read_jsonl
from agent.llm.qwen_client import QwenClient
from agent.plugins.adversarial_verifier.prompts import (
    build_global_consistency_messages,
    build_per_option_refutation_messages,
    extract_verdicts_from_result,
)
from agent.plugins.adversarial_verifier.resolver import resolve_answer
from agent.plugins.adversarial_verifier.triggers import compute_risk_score, should_trigger
from agent.schemas import Question, TokenUsage


def _copy_row(row: dict) -> dict:
    """Return a copy of row with isolated metadata dict (does not mutate input)."""
    return {**row, "metadata": dict(row.get("metadata", {}))}


class AdversarialVerifier:
    """Post-hoc adversarial verification on top of V14 results."""

    def __init__(self, llm: QwenClient, mode: str = "conservative") -> None:
        """Initialize the verifier.

        Args:
            llm: QwenClient instance for API calls.
            mode: "conservative" (default) or "aggressive".
        """
        self.llm = llm
        self.mode = mode
        self.total_usage = TokenUsage()

    def verify(
        self,
        v14_results: list[dict],
        question_map: dict[str, Question],
    ) -> tuple[list[dict], dict]:
        """Run adversarial verification over all V14 results.

        Args:
            v14_results: list of answer result dicts from V14 JSONL.
            question_map: qid -> Question mapping.

        Returns:
            (verified_results, summary) where verified_results is a list of
            result dicts (same schema as V14 + verification metadata),
            and summary is a stats dict.
        """
        verified: list[dict] = []
        stats = {
            "total": len(v14_results),
            "triggered": 0,
            "modified": 0,
            "stage1_strong_refutations_found": 0,
            "stage2_inconsistencies_found": 0,
            "errors": 0,
            "total_prompt_tokens": 0,
            "total_completion_tokens": 0,
        }

        for row in v14_results:
            qid = row["qid"]
            question = question_map.get(qid)
            if question is None:
                # 无题目数据无法验证，原样透传
                verified.append(_copy_row(row))
                continue

            assessment = compute_risk_score(row, question)
            if not should_trigger(assessment, mode=self.mode):
                verified.append(_copy_row(row))
                continue

            stats["triggered"] += 1
            try:
                before = TokenUsage(
                    prompt_tokens=self.total_usage.prompt_tokens,
                    completion_tokens=self.total_usage.completion_tokens,
                )
                verified_row = self._verify_one(row, question, stats)
                verification_prompt = self.total_usage.prompt_tokens - before.prompt_tokens
                verification_completion = self.total_usage.completion_tokens - before.completion_tokens
                verified_row["token_usage"] = {
                    "prompt_tokens": row["token_usage"].get("prompt_tokens", 0) + verification_prompt,
                    "completion_tokens": row["token_usage"].get("completion_tokens", 0) + verification_completion,
                    "total_tokens": row["token_usage"].get("total_tokens", 0) + verification_prompt + verification_completion,
                }
                verified_row["metadata"]["adversarial_verification"]["verification_prompt_tokens"] = verification_prompt
                verified_row["metadata"]["adversarial_verification"]["verification_completion_tokens"] = verification_completion
                verified.append(verified_row)
            except Exception as exc:
                stats["errors"] += 1
                # 出错时保留 V14 原始答案不变
                error_row = _copy_row(row)
                error_row.setdefault("metadata", {})["adversarial_verification"] = {
                    "error": str(exc),
                    "answer_kept": True,
                }
                verified.append(error_row)

        stats["total_prompt_tokens"] = self.total_usage.prompt_tokens
        stats["total_completion_tokens"] = self.total_usage.completion_tokens
        return verified, stats

    def _verify_one(
        self, row: dict, question: Question, stats: dict
    ) -> dict:
        """Run verification on a single question.

        Returns a new result dict (does NOT mutate the original).
        """
        original_answer = row["answer"]
        verdicts = extract_verdicts_from_result(row, question)

        # --- 第一阶段：逐选项反驳 ---
        stage1_results = []
        for opt_key, opt_text in sorted(question.options.items()):
            v = verdicts.get(opt_key, {})
            evidence_texts = v.get("evidence_texts", [])
            if not evidence_texts:
                # 无证据文本时回退到 top 证据条目
                evidence_texts = [
                    item.get("evidence_text", "")[:1000]
                    for item in row.get("evidence", [])[:3]
                ]

            messages = build_per_option_refutation_messages(
                question,
                opt_key,
                opt_text,
                v.get("verdict", "insufficient"),
                v.get("reason", ""),
                evidence_texts,
            )
            response = self.llm.chat(
                messages,
                temperature=0.0,
                max_tokens=256,
                enable_thinking=False,
            )
            self.total_usage.add(response.usage)
            parsed = _parse_json(response.text)
            stage1_results.append({
                "option": opt_key,
                "original_verdict": v.get("verdict", "insufficient"),
                "refutation_found": parsed.get("refutation_found", False),
                "refutation_detail": parsed.get("refutation_detail", ""),
                "refutation_strength": parsed.get("refutation_strength", "none"),
                "raw_response": response.text,
            })

        has_strong = any(
            r.get("refutation_found") and r.get("refutation_strength") == "strong"
            for r in stage1_results
        )
        if has_strong:
            stats["stage1_strong_refutations_found"] += 1

        # --- 第二阶段：全局一致性检查 ---
        stage2_result = {"inconsistency_found": False}
        if question.answer_format == "multi":
            # 全局一致性检查对多选题最有价值
            all_verdicts_for_stage2 = {
                key: {
                    "verdict": verdicts.get(key, {}).get("verdict", "insufficient"),
                    "reason": verdicts.get(key, {}).get("reason", ""),
                }
                for key in sorted(question.options)
            }
            messages = build_global_consistency_messages(
                question, all_verdicts_for_stage2, original_answer
            )
            response = self.llm.chat(
                messages,
                temperature=0.0,
                max_tokens=256,
                enable_thinking=False,
            )
            self.total_usage.add(response.usage)
            stage2_result = _parse_json(response.text)
            if stage2_result.get("inconsistency_found"):
                stats["stage2_inconsistencies_found"] += 1

        # --- 仲裁 ---
        resolved = resolve_answer(
            question, original_answer, stage1_results, stage2_result, mode=self.mode
        )

        if resolved.modified:
            stats["modified"] += 1

        # --- 构建输出行（不修改原始数据） ---
        new_row = _copy_row(row)
        new_row["answer"] = resolved.answer
        new_row["confidence"] = (
            row["confidence"] if resolved.kept_original
            else max(0.5, row["confidence"] - 0.1)
        )
        new_row.setdefault("metadata", {})
        new_row["metadata"]["adversarial_verification"] = {
            "triggered": True,
            "mode": self.mode,
            "kept_original": resolved.kept_original,
            "modified": resolved.modified,
            "reason": resolved.reason,
            "stage1_refutations": [
                {
                    "option": r["option"],
                    "refutation_found": r["refutation_found"],
                    "refutation_strength": r["refutation_strength"],
                    "refutation_detail": r["refutation_detail"][:300],
                }
                for r in stage1_results
            ],
            "stage2_inconsistency_found": stage2_result.get("inconsistency_found", False),
            "stage2_suggested_answer": stage2_result.get("suggested_answer", ""),
            "stage2_reason": stage2_result.get("reason", ""),
        }
        return new_row


def _parse_json(text: str) -> dict:
    """Safely parse JSON from LLM response, handling markdown fences."""
    try:
        from agent.reasoning.answer_parser import extract_json_object
        return extract_json_object(text) or {}
    except Exception:
        return {}


def load_v14_results(results_path: str | Path) -> list[dict]:
    """Load V14 answer_results.jsonl as a list of dicts."""
    return list(read_jsonl(Path(results_path)))


def build_question_map(questions_root: str | Path) -> dict[str, Question]:
    """Load questions and build qid -> Question map."""
    questions = load_questions(Path(questions_root))
    return {q.qid: q for q in questions}
