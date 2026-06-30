from __future__ import annotations

"""Retrieval Gap Detector — coverage assessment and targeted re-retrieval.

Detects when retrieved evidence is insufficient to answer the question
and generates targeted follow-up queries.
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class CoverageReport:
    """Coverage assessment for a question's evidence."""
    qid: str = ""
    per_option: dict[str, str] = field(default_factory=dict)
    """option_letter → 'sufficient' | 'insufficient(缺失X)' """

    missing_info: list[str] = field(default_factory=list)
    """List of specific missing information descriptions."""

    overall_sufficient: bool = False
    """Whether the evidence is overall sufficient."""

    coverage_ratio: float = 0.0
    """Fraction of options with sufficient evidence."""


class RetrievalGapDetector:
    """Detects gaps in retrieved evidence and generates follow-up queries."""

    def __init__(self, coverage_threshold: float = 0.6):
        self.coverage_threshold = coverage_threshold

    def assess_coverage_rule_based(
        self,
        evidence_chunks: list[dict[str, Any]],
        options: dict[str, str],
        question: str = "",
        doc_ids: list[str] | None = None,
    ) -> CoverageReport:
        """Fast rule-based coverage assessment (no Qwen call).

        Checks simple heuristics:
        - Does each option have at least 1 dedicated evidence chunk?
        - Is there a minimum character count per option?
        - Does calculation question have numeric evidence?
        - Is multi-doc question supported by multiple docs?
        """
        import re

        report = CoverageReport()
        total = len(options)
        sufficient = 0

        for letter, opt_text in options.items():
            opt_keywords = set(opt_text)
            opt_chars = 0
            has_numeric = False

            for chunk in evidence_chunks:
                text = chunk.get("text", "")
                opt_label = chunk.get("_option_label", "")
                if opt_label == letter:
                    opt_chars += len(text)
                    if not has_numeric and re.search(r'\d+\.?\d*', text):
                        has_numeric = True
                elif any(kw in text for kw in list(opt_keywords)[:5] if len(kw) >= 2):
                    opt_chars += len(text) * 0.5  # partial match
                    if not has_numeric and re.search(r'\d+\.?\d*', text):
                        has_numeric = True

            if opt_chars >= 50:  # Lowered from 100 for Chinese text
                report.per_option[letter] = "sufficient"
                sufficient += 1
            else:
                report.per_option[letter] = f"insufficient(仅{int(opt_chars)}字符)"

        # Extra checks
        # 1. Calculation question → check for numeric evidence
        is_calc = any(kw in question for kw in ["计算", "比例", "金额", "同比", "占比", "增长"])
        if is_calc:
            total_nums = sum(
                1 for chunk in evidence_chunks
                if re.search(r'\d+\.?\d*', chunk.get("text", ""))
            )
            if total_nums < 2:
                report.missing_info.append("计算题缺乏数值证据")

        # 2. Multi-doc question → check evidence spans multiple docs
        if doc_ids and len(doc_ids) >= 2:
            chunk_docs = set(
                c.get("doc_id", "") for c in evidence_chunks if c.get("doc_id")
            )
            if len(chunk_docs) < 2:
                report.missing_info.append(f"跨文档题目但证据仅来自单一文档: {chunk_docs}")

        report.coverage_ratio = sufficient / max(total, 1)
        report.overall_sufficient = report.coverage_ratio >= self.coverage_threshold

        if not report.overall_sufficient:
            for letter, status in report.per_option.items():
                if "insufficient" in status:
                    report.missing_info.append(f"选项{letter}证据不足: {options.get(letter, '')[:50]}")
                    break

        return report

    def generate_gap_queries(
        self,
        report: CoverageReport,
        options: dict[str, str],
        original_question: str,
    ) -> list[str]:
        """Generate targeted queries to fill evidence gaps.

        Based on which options have insufficient coverage, extracts
        key terms from the option text as new search queries.
        """
        from agent.text_utils import tokenize

        queries: list[str] = []
        for letter, status in report.per_option.items():
            if "insufficient" in status:
                opt_text = options.get(letter, "")
                # Use keywords from the option as a new query
                keywords = tokenize(opt_text)
                if keywords:
                    # Take the most distinctive keywords
                    query = " ".join(keywords[:6])
                    queries.append(query)

        # Also add generic fallback: original question
        if queries:
            queries.append(original_question)

        return queries

    def assess_with_qwen(
        self,
        evidence_text: str,
        options: dict[str, str],
        question: str,
        qwen_client: Any,
    ) -> CoverageReport:
        """Use Qwen to assess evidence coverage (more accurate but costs tokens).

        Only call this when rule-based assessment is ambiguous.
        """
        import json

        if not qwen_client or not qwen_client.available():
            return self.assess_coverage_rule_based(
                [{"text": evidence_text}], options
            )

        messages = [
            {"role": "system", "content": (
                "你是证据覆盖度评估器。对每个选项判断证据是否充足。"
                "输出JSON: {per_option: {A: 'sufficient'|'insufficient(原因)'}, "
                "missing_info: ['缺失X信息'], overall_sufficient: bool}"
            )},
            {"role": "user", "content": json.dumps({
                "question": question,
                "options": options,
                "evidence": evidence_text[:3000],
            }, ensure_ascii=False)},
        ]

        try:
            data = qwen_client.chat_json_for_stage(
                messages, stage="extract_facts", difficulty="medium",
            )
            report = CoverageReport()
            report.per_option = data.get("per_option", {})
            report.missing_info = data.get("missing_info", [])
            report.overall_sufficient = data.get("overall_sufficient", False)

            sufficient = sum(
                1 for v in report.per_option.values()
                if v == "sufficient"
            )
            report.coverage_ratio = sufficient / max(len(options), 1)

            return report
        except Exception:
            return self.assess_coverage_rule_based(
                [{"text": evidence_text}], options
            )
