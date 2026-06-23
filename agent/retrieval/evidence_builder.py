from __future__ import annotations

"""Structured evidence builder — assembles evidence in domain-aware formats.

Replaces the flat evidence_packer.py with structured formats:
- Comparison: Cross-document comparison table
- Calculation: Structured numeric extraction table
- Compliance: Clause citations with matter mapping
- Judgment: Per-option evidence with Pro/Con analysis
"""

import json
import re
from typing import Any


def classify_question_type(
    question: str,
    options: dict[str, str],
    answer_format: str,
    domain: str,
    doc_ids: list[str],
) -> str:
    """Classify question into one of 4 structure types.

    Returns: 'comparison', 'calculation', 'compliance', or 'judgment'
    """
    q_lower = question

    # Comparison: multiple docs + "比较"/"差异"/"不同"
    if len(doc_ids) >= 2:
        if any(kw in q_lower for kw in ["比较", "差异", "不同", "区别", "对比"]):
            return "comparison"
        # Also check if options compare across entities
        if any(kw in q_lower for kw in ["两者", "二者", "分别", "各自"]):
            return "comparison"

    # Calculation: numeric operations
    if domain == "insurance":
        if any(kw in q_lower for kw in [
            "保险金", "退保", "赔付", "给付", "现金价值", "账户价值",
            "计算", "金额", "赔偿", "理赔"
        ]):
            return "calculation"

    if domain == "financial_reports":
        if any(kw in q_lower for kw in [
            "增长", "下降", "比例", "占比", "同比", "变化", "率",
            "营业收入", "净利润", "研发投入", "现金流"
        ]):
            return "calculation"

    # Compliance: regulatory
    if domain == "regulatory":
        return "compliance"

    # Financial contracts
    if domain == "financial_contracts":
        if any(kw in q_lower for kw in [
            "比较", "对比", "差异", "区别"
        ]):
            return "comparison"
        if any(kw in q_lower for kw in [
            "发行规模", "利率", "期限", "评级", "金额", "比例", "条款"
        ]):
            return "calculation"

    # Research
    if domain == "research":
        if any(kw in q_lower for kw in [
            "增长率", "市场份额", "规模", "预测", "数据"
        ]):
            return "calculation"

    # Default: judgment
    return "judgment"


def build_structured_evidence(
    merged_chunks: list[dict[str, Any]],
    evidence_by_option: dict[str, list[dict[str, Any]]],
    q: Any,  # QuestionRecord
    max_tokens: int = 5000,
) -> tuple[str, dict[str, Any]]:
    """Build structured evidence text based on question type.

    Args:
        merged_chunks: Ranked chunks from retrieval.
        evidence_by_option: Chunks per option letter.
        q: QuestionRecord with question, options, domain, doc_ids, answer_format.
        max_tokens: Maximum evidence budget in tokens.

    Returns:
        (evidence_text, stats_dict)
    """
    q_type = classify_question_type(
        q.question, q.options, q.answer_format, q.domain, q.doc_ids
    )

    if q_type == "comparison":
        evidence_text, stats = _build_comparison_evidence(
            merged_chunks, evidence_by_option, q, max_tokens
        )
    elif q_type == "calculation":
        evidence_text, stats = _build_calculation_evidence(
            merged_chunks, evidence_by_option, q, max_tokens
        )
    elif q_type == "compliance":
        evidence_text, stats = _build_compliance_evidence(
            merged_chunks, evidence_by_option, q, max_tokens
        )
    else:
        evidence_text, stats = _build_judgment_evidence(
            merged_chunks, evidence_by_option, q, max_tokens
        )

    stats["question_type"] = q_type
    return evidence_text, stats


# ============================================================================
# Comparison evidence format
# ============================================================================

def _build_comparison_evidence(
    merged_chunks: list[dict[str, Any]],
    evidence_by_option: dict[str, list[dict[str, Any]]],
    q: Any,
    max_tokens: int,
) -> tuple[str, dict[str, Any]]:
    """Build cross-document comparison evidence."""
    doc_ids = q.doc_ids if q.doc_ids else []
    if not doc_ids:
        # Auto-detect from chunks
        doc_ids = list(set(c.get("doc_id", "") for c in merged_chunks if c.get("doc_id")))

    # Group chunks by document
    doc_chunks: dict[str, list[dict[str, Any]]] = {d: [] for d in doc_ids}
    for chunk in merged_chunks:
        did = chunk.get("doc_id", "")
        if did in doc_chunks:
            doc_chunks[did].append(chunk)
        else:
            # Unknown doc
            doc_chunks.setdefault(did, []).append(chunk)

    lines: list[str] = []
    lines.append("【跨文档对比证据】")
    lines.append(f"题目涉及 {len(doc_ids)} 份文档：{', '.join(doc_ids)}")
    lines.append("")

    # Per-document evidence sections
    eid_counter = 0
    char_budget = max_tokens * 4
    total_chars = 0

    for i, doc_id in enumerate(doc_ids):
        chunks = doc_chunks.get(doc_id, [])
        if not chunks:
            continue

        lines.append(f"══════ 文档{i + 1}: {doc_id} ══════")
        total_chars += len(lines[-1])

        # Sort chunks by relevance
        chunks.sort(key=lambda c: c.get("_relevance_score", c.get("score", 0)), reverse=True)

        for chunk in chunks[:8]:  # Max 8 chunks per doc (was 6)
            if total_chars > char_budget:
                break
            eid_counter += 1
            text = chunk.get("text", "")
            heading = _format_heading(chunk)
            density_str = f"(密度:{chunk.get('_density', chunk.get('_relevance_score', 0)):.0f})" if chunk.get("_density") or chunk.get("_relevance_score") else ""

            chunk_line = f"\n[E{eid_counter}] {density_str}"
            if heading:
                chunk_line += f" {heading}"
            chunk_line += f"\n{text[:1200]}"

            lines.append(chunk_line)
            total_chars += len(chunk_line)

        lines.append("")

    # Cross-comparison hints
    if len(doc_ids) >= 2:
        lines.append("─" * 40)
        lines.append("【跨文档关键事实对比】")
        lines.append("以下提取各文档的关键数值声明，请逐项对比判断：")

        # Extract key numeric facts per document
        for di, doc_id in enumerate(doc_ids):
            chunks = doc_chunks.get(doc_id, [])
            doc_facts = []
            for chunk in chunks[:8]:
                text = chunk.get("text", "")
                # Extract sentences with numbers
                for sent in re.split(r'[。；\n]', text):
                    sent = sent.strip()
                    if len(sent) > 10 and re.search(r'\d+\.?\d*', sent):
                        if len(sent) < 200:
                            doc_facts.append(sent[:150])
            if doc_facts:
                lines.append(f"\n文档{di + 1} ({doc_id}) 关键数据:")
                for fact in doc_facts[:5]:  # Top 5 numeric facts per doc
                    lines.append(f"  • {fact}")

        lines.append("")
        lines.append("【对比要点】请关注以下维度的跨文档差异：")
        lines.append("- 数值差异：同一指标在不同文档中的数值")
        lines.append("- 条款差异：同类条款在不同文档中的表述差异")
        lines.append("- 条件差异：触发条件/适用范围的差异")

    evidence_text = "\n".join(lines)
    if len(evidence_text) > char_budget:
        evidence_text = evidence_text[:char_budget] + "\n...(已截断)"

    stats = {
        "num_evidence": eid_counter,
        "num_docs": len(doc_ids),
        "total_chars": len(evidence_text),
    }
    return evidence_text, stats


# ============================================================================
# Calculation evidence format
# ============================================================================

def _build_calculation_evidence(
    merged_chunks: list[dict[str, Any]],
    evidence_by_option: dict[str, list[dict[str, Any]]],
    q: Any,
    max_tokens: int,
) -> tuple[str, dict[str, Any]]:
    """Build calculation-focused evidence with numeric extraction."""
    lines: list[str] = []
    lines.append("【数值提取证据】")
    lines.append("以下从证据中提取的数值信息，用于计算和判断：")
    lines.append("")

    char_budget = max_tokens * 4
    total_chars = len("\n".join(lines))

    # Extract and display numeric facts
    numeric_chunks = []
    non_numeric_chunks = []
    for chunk in merged_chunks:
        text = chunk.get("text", "")
        num_count = len(re.findall(r'\d+\.?\d*', text))
        if num_count >= 3:
            numeric_chunks.append(chunk)
        else:
            non_numeric_chunks.append(chunk)

    # Sort numeric chunks by relevance
    numeric_chunks.sort(key=lambda c: c.get("_relevance_score", 0), reverse=True)

    eid_counter = 0
    chunk_pool = numeric_chunks[:8] + non_numeric_chunks

    for chunk in chunk_pool:
        if total_chars > char_budget:
            break
        eid_counter += 1
        text = chunk.get("text", "")
        heading = _format_heading(chunk)

        chunk_line = f"[E{eid_counter}]"
        if heading:
            chunk_line += f" ({heading})"
        chunk_line += f"\n{text[:1500]}"

        lines.append(chunk_line)
        total_chars += len(chunk_line)

        # If table, add extended content and check for joint context
        if chunk.get("chunk_type") == "table":
            # Add table context if available
            ctx_before = chunk.get("table_context_before", "")
            ctx_after = chunk.get("table_context_after", "")
            if ctx_before and total_chars + len(ctx_before) <= char_budget:
                lines.append(f"  [表格说明上文] {ctx_before[:200]}")
                total_chars += len(ctx_before[:200])
            if ctx_after and total_chars + len(ctx_after) <= char_budget:
                lines.append(f"  [表格说明下文] {ctx_after[:200]}")
                total_chars += len(ctx_after[:200])
            # Extend table content
            if len(text) > 1500:
                extra = text[1500:2000]
                if total_chars + len(extra) <= char_budget:
                    lines.append(extra)
                    total_chars += len(extra)

    # Add per-option evidence
    lines.append("")
    lines.append("─" * 40)
    lines.append("【逐选项相关证据】")
    for letter in sorted(q.options.keys()):
        opt_chunks = evidence_by_option.get(letter, [])
        if not opt_chunks:
            continue
        # Already counted above, just add option label
        best = opt_chunks[0] if opt_chunks else None
        if best:
            cid = best.get("chunk_id", "")
            lines.append(f"选项{letter}: 最相关证据={cid}")

    evidence_text = "\n".join(lines)
    if len(evidence_text) > char_budget:
        evidence_text = evidence_text[:char_budget]

    stats = {
        "num_evidence": eid_counter,
        "numeric_chunks": len(numeric_chunks),
        "total_chars": len(evidence_text),
    }
    return evidence_text, stats


# ============================================================================
# Compliance evidence format
# ============================================================================

def _build_compliance_evidence(
    merged_chunks: list[dict[str, Any]],
    evidence_by_option: dict[str, list[dict[str, Any]]],
    q: Any,
    max_tokens: int,
) -> tuple[str, dict[str, Any]]:
    """Build compliance-focused evidence with clause citations."""
    lines: list[str] = []
    lines.append("【法规合规判断证据】")
    lines.append("请严格依据以下法条原文进行合规性判断：")
    lines.append("")

    char_budget = max_tokens * 4
    total_chars = len("\n".join(lines))

    # Extract clause-type chunks first (highest priority for compliance)
    clause_chunks = [c for c in merged_chunks if c.get("chunk_type") == "clause"]
    other_chunks = [c for c in merged_chunks if c.get("chunk_type") != "clause"]

    # Remove duplicate clauses (same clause_num)
    seen_clauses: set[str] = set()
    deduped_clauses = []
    for c in clause_chunks:
        text = c.get("text", "")
        # Extract clause number as dedup key
        clause_match = re.search(r'第[一二三四五六七八九十百千\d]+条', text[:100])
        key = clause_match.group(0) if clause_match else text[:60]
        if key not in seen_clauses:
            seen_clauses.add(key)
            deduped_clauses.append(c)

    eid_counter = 0

    # Priority: clauses → tables → other chunks
    all_sorted = deduped_clauses + other_chunks

    for chunk in all_sorted:
        if total_chars > char_budget:
            break
        eid_counter += 1
        text = chunk.get("text", "")
        heading = _format_heading(chunk)
        ctype = chunk.get("chunk_type", "paragraph")

        type_label = ""
        if ctype == "clause":
            type_label = " [法条原文]"
        elif ctype == "table":
            type_label = " [表格数据]"

        chunk_line = f"[E{eid_counter}]{type_label}"
        if heading:
            chunk_line += f" {heading}"
        chunk_line += f"\n{text[:1000]}"

        lines.append(chunk_line)
        total_chars += len(chunk_line)

    # Matter-to-clause mapping
    lines.append("")
    lines.append("─" * 40)
    lines.append("【事项-法条映射提示】")
    lines.append("对题目中每个事项，请定位到对应的法条进行判断：")
    lines.append('- 引用法条时必须使用精确条编号（如“第47条”）')
    lines.append('- 区分“应当”(强制)和“可以”(选择)')
    lines.append("- 注意法规施行日期与案件时间点的先后")

    evidence_text = "\n".join(lines)
    if len(evidence_text) > char_budget:
        evidence_text = evidence_text[:char_budget]

    stats = {
        "num_evidence": eid_counter,
        "clause_chunks": len(deduped_clauses),
        "total_chars": len(evidence_text),
    }
    return evidence_text, stats


# ============================================================================
# Judgment evidence format
# ============================================================================

def _build_judgment_evidence(
    merged_chunks: list[dict[str, Any]],
    evidence_by_option: dict[str, list[dict[str, Any]]],
    q: Any,
    max_tokens: int,
) -> tuple[str, dict[str, Any]]:
    """Build per-option judgment evidence (default format)."""
    lines: list[str] = []
    lines.append("【判断型证据】")
    lines.append("")

    char_budget = max_tokens * 4
    total_chars = len("\n".join(lines))
    eid_counter = 0

    # Present evidence organized by option relevance
    for letter in sorted(q.options.keys()):
        if total_chars > char_budget:
            break

        opt_chunks = evidence_by_option.get(letter, [])
        if not opt_chunks:
            continue

        lines.append(f"── 选项{letter}相关证据 ──")
        total_chars += len(lines[-1])

        for chunk in opt_chunks[:3]:
            if total_chars > char_budget:
                break
            eid_counter += 1
            text = chunk.get("text", "")
            heading = _format_heading(chunk)

            chunk_line = f"\n[E{eid_counter}] [Option {letter}]"
            if heading:
                chunk_line += f" {heading}"
            chunk_line += f"\n{text[:1000]}"

            lines.append(chunk_line)
            total_chars += len(chunk_line)

        lines.append("")

    # Add remaining general evidence
    seen_ids = set()
    for letter in q.options:
        for c in evidence_by_option.get(letter, []):
            seen_ids.add(c.get("chunk_id", ""))

    general_chunks = [c for c in merged_chunks if c.get("chunk_id", "") not in seen_ids]
    general_chunks.sort(key=lambda c: c.get("_relevance_score", 0), reverse=True)

    if general_chunks:
        lines.append("── 通用背景证据 ──")
        for chunk in general_chunks[:4]:
            if total_chars > char_budget:
                break
            eid_counter += 1
            text = chunk.get("text", "")

            chunk_line = f"\n[E{eid_counter}] {text[:800]}"
            lines.append(chunk_line)
            total_chars += len(chunk_line)

    # Evidence synthesis summary
    if eid_counter > 0:
        lines.append("")
        lines.append("─" * 40)
        lines.append("【证据综合提示】")
        lines.append("请综合以上所有[Ex]证据进行判断：")
        lines.append("- 多个证据共同支持的结论 → 置信度应更高")
        lines.append("- 证据之间如有矛盾 → 注明冲突并降低置信度")
        lines.append("- 单一证据支持的结论 → 注明证据编号，不要过度推广")

    evidence_text = "\n".join(lines)
    if len(evidence_text) > char_budget:
        evidence_text = evidence_text[:char_budget]

    stats = {
        "num_evidence": eid_counter,
        "options_covered": sum(1 for k in q.options if evidence_by_option.get(k)),
        "total_chars": len(evidence_text),
    }
    return evidence_text, stats


# ============================================================================
# Helpers
# ============================================================================

def _format_heading(chunk: dict[str, Any]) -> str:
    """Format heading path for a chunk."""
    heading = chunk.get("heading_path", [])
    if isinstance(heading, str):
        try:
            heading = json.loads(heading)
        except json.JSONDecodeError:
            heading = []
    if heading:
        return " > ".join(str(h) for h in heading[:3])
    return ""


# ============================================================================
# Backward-compatible wrapper
# ============================================================================

def pack_evidence_progressive(
    merged_chunks: list[dict[str, Any]],
    evidence_by_option: dict[str, list[dict[str, Any]]],
    options: dict[str, str],
    max_tokens: int = 5000,
    max_chunks_per_option: int = 3,
    question: str = "",
    domain: str = "",
    doc_ids: list[str] | None = None,
    answer_format: str = "mcq",
) -> tuple[str, dict[str, Any]]:
    """Backward-compatible wrapper matching the old pack_evidence_progressive API.

    Delegates to build_structured_evidence with a minimal QuestionRecord-like object.
    """
    # Create a simple namespace object matching QuestionRecord interface
    class _Q:
        pass
    q = _Q()
    q.question = question or ""
    q.options = options
    q.domain = domain or ""
    q.doc_ids = doc_ids or []
    q.answer_format = answer_format

    return build_structured_evidence(
        merged_chunks=merged_chunks,
        evidence_by_option=evidence_by_option,
        q=q,
        max_tokens=max_tokens,
    )
