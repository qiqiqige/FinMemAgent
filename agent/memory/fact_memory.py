from __future__ import annotations

"""Fact Memory V2 — Hybrid fact extraction with regex + table + Qwen.

Level 3 of the five-layer HMM. Three-phase extraction:
Phase 1: Fast regex extraction (all chunks) — expanded patterns
Phase 2: Table cell parsing (table chunks) — markdown table → cell facts
Phase 3: Qwen-assisted extraction (top-K chunks) — complex relations
"""

import json
import re
from typing import Any

from agent.schemas import FactRecord
from agent.text_utils import extract_clause_refs, extract_entities, detect_obligations


# ============================================================================
# Phase 1: Expanded Regex Patterns
# ============================================================================

# Basic value + unit: 6023.15亿元, 1234.56万元, 65.2%
_RE_VALUE_UNIT = re.compile(
    r"([\d,]+\.?\d*)\s*(亿?元|万?元|%|个百分点|倍|亿美元|万亿美元|港元|美元|欧元)"
)

# Range: 500-600万元, 10%-15%
_RE_RANGE = re.compile(
    r"(\d+\.?\d*)\s*[-–—至到]\s*(\d+\.?\d*)\s*(亿?元|万?元|%|个百分点)"
)

# Year-over-year: 同比增长10.92%, 较上年同期增长5.3%
_RE_YOY = re.compile(
    r"(?:同比|较上年(?:同期)?|比上年(?:同期)?)[增减长降]\s*([\d.]+)\s*%"
)

# Specific metric + value: 营业收入为6023.15亿元, 资产负债率65.2%
_RE_METRIC_VALUE = re.compile(
    r"(营业收入|营业总收入|净利润|归母净利润|扣非净利润|研发投入|"
    r"经营(?:性)?现金流|资产负债率|毛利率|净利率|ROE|ROA|EPS|"
    r"总资产|净资产|保费收入|现金价值|基本保险金额|身故保险金|"
    r"担保金额|注册资本|募集资金|持股比例|表决权)"
    r"\s*(?:为|约|达|:|：)?\s*"
    r"([\d,]+\.?\d*)\s*(亿?元|万?元|%|个百分点)?"
)

# Per-share: 每股收益0.85元, 基本每股收益1.23元
_RE_PER_SHARE = re.compile(
    r"(?:基本)?每股(?:收益|净资产|股利|分红)\s*[:：]?\s*([\d.]+)\s*元"
)

# Comparison: A高于B, X超过Y, M不到N
_RE_COMPARISON = re.compile(
    r"(\S+?)\s*(高于|低于|超过|大于|小于|不到|不足|达到|超过)\s*(\S+?)\s*"
    r"(?:约|大约|将近)?\s*([\d,]+\.?\d*)?\s*(亿?元|万?元|%)?"
)

# Conditional: 若/如/当...时/在...情况下
_RE_CONDITIONAL = re.compile(
    r"(若|如|如果|当|在)\s*(.{5,80}?)\s*(?:时|情况下|的条件下|的场合)"
    r"\s*(.{5,100}?)(?:[。；，]|$)"
)

# Temporal: 2025年3月31日, 2025-03-31
_RE_TEMPORAL = re.compile(
    r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
)


def _extract_numeric_facts(text: str, source_id: str = "") -> list[FactRecord]:
    """Phase 1a: Extract numeric facts using expanded regex patterns."""
    facts: list[FactRecord] = []
    seen_values: set[str] = set()

    # Pattern 1: basic value + unit
    for m in _RE_VALUE_UNIT.finditer(text):
        raw_val = m.group(1).replace(",", "")
        unit = m.group(2)
        try:
            val = float(raw_val)
        except ValueError:
            continue
        key = f"{raw_val}{unit}"
        if key in seen_values:
            continue
        seen_values.add(key)
        facts.append(FactRecord(
            fact_id=f"{source_id}_nval_{len(facts)}",
            fact_type="numeric",
            object_value=f"{raw_val}{unit}",
            value_norm=val,
            unit=unit,
            source_chunk_id=source_id,
            confidence=0.95,
        ))

    # Pattern 2: range values
    for m in _RE_RANGE.finditer(text):
        try:
            lo = float(m.group(1))
            hi = float(m.group(2))
        except ValueError:
            continue
        unit = m.group(3)
        facts.append(FactRecord(
            fact_id=f"{source_id}_nrange_{len(facts)}",
            fact_type="numeric",
            object_value=f"{lo}-{hi}{unit}",
            value_norm=(lo + hi) / 2,  # Use midpoint
            unit=unit,
            source_chunk_id=source_id,
            confidence=0.90,
        ))

    # Pattern 3: year-over-year percentages
    for m in _RE_YOY.finditer(text):
        try:
            pct = float(m.group(1))
        except ValueError:
            continue
        facts.append(FactRecord(
            fact_id=f"{source_id}_nyoy_{len(facts)}",
            fact_type="numeric",
            object_value=f"同比{m.group(0)}",
            value_norm=pct,
            unit="%",
            source_chunk_id=source_id,
            confidence=0.90,
        ))

    # Pattern 4: named metric + value
    for m in _RE_METRIC_VALUE.finditer(text):
        metric = m.group(1)
        raw_val = m.group(2).replace(",", "")
        unit = m.group(3) or ""
        try:
            val = float(raw_val)
        except ValueError:
            continue
        facts.append(FactRecord(
            fact_id=f"{source_id}_nmet_{len(facts)}",
            fact_type="numeric",
            predicate=metric,
            object_value=f"{raw_val}{unit}",
            value_norm=val,
            unit=unit,
            source_chunk_id=source_id,
            confidence=0.95,
        ))

    # Pattern 5: per-share values
    for m in _RE_PER_SHARE.finditer(text):
        try:
            val = float(m.group(1))
        except ValueError:
            continue
        facts.append(FactRecord(
            fact_id=f"{source_id}_nps_{len(facts)}",
            fact_type="numeric",
            predicate="每股指标",
            object_value=f"{val}元",
            value_norm=val,
            unit="元",
            source_chunk_id=source_id,
            confidence=0.90,
        ))

    return facts


def _extract_comparison_facts(text: str, source_id: str = "") -> list[FactRecord]:
    """Phase 1b: Extract comparison facts."""
    facts: list[FactRecord] = []
    for m in _RE_COMPARISON.finditer(text):
        left = m.group(1)
        op = m.group(2)
        right = m.group(3)
        val_str = m.group(4)
        unit = m.group(5) or ""

        val = None
        if val_str:
            try:
                val = float(val_str.replace(",", ""))
            except ValueError:
                pass

        facts.append(FactRecord(
            fact_id=f"{source_id}_cmp_{len(facts)}",
            fact_type="numeric",
            predicate=f"{left} {op} {right}",
            object_value=f"{val_str}{unit}" if val_str else "",
            value_norm=val,
            unit=unit,
            source_chunk_id=source_id,
            confidence=0.80,
        ))
    return facts


def _extract_conditional_facts(text: str, source_id: str = "") -> list[FactRecord]:
    """Phase 1c: Extract conditional (if-then) facts."""
    facts: list[FactRecord] = []
    for m in _RE_CONDITIONAL.finditer(text):
        condition = m.group(2).strip()
        result = m.group(3).strip()
        if len(condition) >= 4 and len(result) >= 4:
            facts.append(FactRecord(
                fact_id=f"{source_id}_cond_{len(facts)}",
                fact_type="obligation",  # Using obligation type for conditionals
                predicate=condition,
                object_value=result,
                source_chunk_id=source_id,
                confidence=0.75,
            ))
    return facts


def _extract_temporal_facts(text: str, source_id: str = "") -> list[FactRecord]:
    """Phase 1d: Extract temporal (date+event) facts."""
    facts: list[FactRecord] = []
    for m in _RE_TEMPORAL.finditer(text):
        year, month, day = m.group(1), m.group(2), m.group(3)
        date_str = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
        # Get surrounding context
        ctx_start = max(0, m.start() - 30)
        ctx_end = min(len(text), m.end() + 80)
        ctx = text[ctx_start:ctx_end].strip()
        facts.append(FactRecord(
            fact_id=f"{source_id}_tmp_{len(facts)}",
            fact_type="numeric",  # Using numeric type for dates
            predicate="日期",
            object_value=f"{date_str}: {ctx}",
            value_norm=float(year + month + day),  # YYYYMMDD as sortable number
            unit="",
            source_chunk_id=source_id,
            confidence=0.85,
        ))
    return facts


# ============================================================================
# Phase 2: Table Cell Parsing
# ============================================================================

def _parse_table_cells(text: str, source_id: str = "") -> list[FactRecord]:
    """Phase 2: Parse markdown table into cell-level facts.

    Handles tables like:
    | 项目 | 2024年 | 2025年 |
    |------|--------|--------|
    | 营业收入 | 5430.28亿 | 6023.15亿 |
    """
    facts: list[FactRecord] = []
    lines = [l.strip() for l in text.split('\n') if '|' in l and '---' not in l]

    if len(lines) < 2:
        return facts

    # Parse header row
    header_cells = [c.strip() for c in lines[0].split('|') if c.strip()]
    if len(header_cells) < 2:
        return facts

    # First column is usually "项目/指标", rest are time periods
    col_headers = header_cells[1:]  # e.g., ["2024年", "2025年"]

    # Parse data rows
    for line in lines[1:]:
        cells = [c.strip() for c in line.split('|') if c.strip()]
        if len(cells) < 2:
            continue

        row_header = cells[0]  # e.g., "营业收入"
        values = cells[1:]

        for col_idx, val_text in enumerate(values):
            if col_idx >= len(col_headers):
                break

            # Try to extract numeric value from cell
            val_match = _RE_VALUE_UNIT.search(val_text)
            if val_match:
                raw_val = val_match.group(1).replace(",", "")
                unit = val_match.group(2)
                try:
                    val = float(raw_val)
                except ValueError:
                    continue

                col_header = col_headers[col_idx] if col_idx < len(col_headers) else "?"

                facts.append(FactRecord(
                    fact_id=f"{source_id}_tbl_{len(facts)}",
                    fact_type="numeric",
                    predicate=row_header,
                    object_value=f"{col_header}: {raw_val}{unit}",
                    value_norm=val,
                    unit=unit,
                    source_chunk_id=source_id,
                    confidence=0.90,
                ))

    return facts


# ============================================================================
# Phase 3: Qwen-Assisted Structured Extraction
# ============================================================================

def _qwen_extract_facts(
    chunks: list[dict[str, Any]],
    qwen_client: Any,
    domain: str = "",
) -> list[FactRecord]:
    """Phase 3: Use Qwen to extract complex relational facts from top chunks."""
    if not qwen_client or not qwen_client.available():
        return []

    from agent.reasoning.prompts.fact_extraction_v2 import (
        FACT_EXTRACTION_V2_SYSTEM,
        FACT_EXTRACTION_V2_USER_TEMPLATE,
    )

    # Build evidence for the prompt (top 8 chunks)
    evidence_blocks: list[str] = []
    for i, c in enumerate(chunks[:8]):
        cid = c.get("chunk_id", f"C{i}")
        evidence_blocks.append(f"[{cid}]\n{c.get('text', '')[:600]}")

    evidence_text = "\n\n---\n\n".join(evidence_blocks)
    user_content = FACT_EXTRACTION_V2_USER_TEMPLATE.format(
        evidence_text=evidence_text,
    )

    messages = [
        {"role": "system", "content": FACT_EXTRACTION_V2_SYSTEM},
        {"role": "user", "content": user_content},
    ]

    try:
        data = qwen_client.chat_json_for_stage(
            messages, stage="extract_facts", difficulty="medium",
            max_tokens=2048,
        )
        raw_facts = data.get("facts", [])
    except Exception:
        return []

    # Convert to FactRecord objects
    facts: list[FactRecord] = []
    for rf in raw_facts:
        if not isinstance(rf, dict):
            continue
        fact_type = rf.get("type", "numeric_value")
        # Map Qwen types to our fact types
        type_map = {
            "numeric_value": "numeric",
            "comparison": "numeric",
            "temporal": "numeric",
            "obligation": "obligation",
            "entity_relation": "entity",
            "conditional": "obligation",
        }
        mapped_type = type_map.get(fact_type, "numeric")

        try:
            value_norm = float(rf.get("value", 0) or 0)
        except (ValueError, TypeError):
            value_norm = None

        facts.append(FactRecord(
            fact_id=f"qw_{len(facts)}",
            fact_type=mapped_type,
            subject=rf.get("subject", ""),
            predicate=rf.get("predicate", rf.get("action", "")),
            object_value=str(rf.get("object_value", rf.get("value", ""))),
            value_norm=value_norm,
            unit=str(rf.get("unit", "")),
            source_chunk_id=str(rf.get("source", "")),
            confidence=0.85,  # Qwen-extracted facts have good but not perfect confidence
        ))

    return facts


# ============================================================================
# Main FactMemoryV2 class
# ============================================================================

class FactMemoryV2:
    """Hybrid fact extraction: regex + table + Qwen.

    Extracts structured facts from evidence chunks using three complementary
    methods. Qwen-extracted facts override regex facts when they conflict.
    """

    def __init__(self):
        self._facts: list[FactRecord] = []
        self._by_type: dict[str, list[FactRecord]] = {
            "numeric": [],
            "clause": [],
            "obligation": [],
            "entity": [],
        }

    def extract_all(
        self,
        chunks: list[dict[str, Any]],
        qwen_client: Any | None = None,
        domain: str = "",
    ) -> list[FactRecord]:
        """Extract all facts from evidence chunks using all three phases.

        Args:
            chunks: List of chunk dicts with 'chunk_id', 'text', 'chunk_type' keys.
            qwen_client: Optional Qwen client for Phase 3 extraction.
            domain: Document domain for context.

        Returns:
            List of all extracted FactRecord objects.
        """
        all_facts: list[FactRecord] = []

        for i, chunk in enumerate(chunks):
            text = chunk.get("text", "")
            chunk_id = chunk.get("chunk_id", f"E{i+1}")
            chunk_type = chunk.get("chunk_type", "paragraph")
            source_id = f"E{i+1}"

            # Phase 1: Regex extraction (all chunks, always)
            all_facts.extend(_extract_numeric_facts(text, source_id))
            all_facts.extend(_extract_comparison_facts(text, source_id))
            all_facts.extend(_extract_conditional_facts(text, source_id))
            all_facts.extend(_extract_temporal_facts(text, source_id))

            # Phase 2: Table cell parsing
            if chunk_type == "table" or "|" in text[:200]:
                table_facts = _parse_table_cells(text, source_id)
                # Mark table facts specially
                for tf in table_facts:
                    tf.predicate = f"[TABLE] {tf.predicate}"
                all_facts.extend(table_facts)

        # Also extract entity, clause, and obligation facts from concatenated text
        full_text = " ".join(c.get("text", "") for c in chunks)
        for i, chunk in enumerate(chunks):
            source_id = f"E{i+1}"
            text = chunk.get("text", "")
            # Clause refs
            for cr in extract_clause_refs(text)[:10]:
                all_facts.append(FactRecord(
                    fact_id=f"{source_id}_clause_{len(all_facts)}",
                    fact_type="clause",
                    object_value=cr,
                    source_chunk_id=source_id,
                    confidence=0.95,
                ))
            # Obligations
            for ob in detect_obligations(text)[:10]:
                all_facts.append(FactRecord(
                    fact_id=f"{source_id}_oblig_{len(all_facts)}",
                    fact_type="obligation",
                    predicate=ob["term"],
                    object_value=ob["category"],
                    source_chunk_id=source_id,
                    confidence=0.85,
                ))
            # Entities
            for ent in extract_entities(text)[:10]:
                all_facts.append(FactRecord(
                    fact_id=f"{source_id}_entity_{len(all_facts)}",
                    fact_type="entity",
                    predicate=ent["type"],
                    object_value=ent["name"],
                    source_chunk_id=source_id,
                    confidence=0.90,
                ))

        # Phase 3: Qwen-assisted extraction (top 8 chunks only)
        if qwen_client and qwen_client.available():
            qwen_facts = _qwen_extract_facts(chunks[:8], qwen_client, domain)
            # Qwen facts override regex facts with same source+type
            self._merge_qwen_facts(all_facts, qwen_facts)

        # Deduplicate by normalized content
        all_facts = self._deduplicate(all_facts)

        # Store
        self._facts = all_facts
        for f in all_facts:
            self._by_type[f.fact_type].append(f)

        return all_facts

    def _merge_qwen_facts(
        self,
        regex_facts: list[FactRecord],
        qwen_facts: list[FactRecord],
    ) -> None:
        """Merge Qwen-extracted facts, overriding regex when they conflict.

        A conflict is when both facts have the same source_chunk_id and
        similar predicate/text.
        """
        for qf in qwen_facts:
            # Remove conflicting regex facts
            regex_facts[:] = [
                rf for rf in regex_facts
                if not (
                    rf.source_chunk_id == qf.source_chunk_id
                    and rf.predicate[:20] == qf.predicate[:20]
                    and rf.fact_type == qf.fact_type
                )
            ]
            regex_facts.append(qf)

    @staticmethod
    def _deduplicate(facts: list[FactRecord]) -> list[FactRecord]:
        """Deduplicate facts by text content fingerprint."""
        seen: set[str] = set()
        unique: list[FactRecord] = []
        for f in facts:
            fp = f"{f.fact_type}|{f.predicate[:30]}|{f.object_value[:40]}|{f.source_chunk_id}"
            if fp not in seen:
                seen.add(fp)
                unique.append(f)
        return unique

    # ------------------------------------------------------------------
    # Query methods
    # ------------------------------------------------------------------

    def get_numeric_facts(self) -> list[FactRecord]:
        return self._by_type.get("numeric", [])

    def get_clause_facts(self) -> list[FactRecord]:
        return self._by_type.get("clause", [])

    def get_obligation_facts(self) -> list[FactRecord]:
        return self._by_type.get("obligation", [])

    def get_entity_facts(self) -> list[FactRecord]:
        return self._by_type.get("entity", [])

    def get_all(self) -> list[FactRecord]:
        return list(self._facts)

    def get_by_source(self, source_id: str) -> list[FactRecord]:
        return [f for f in self._facts if f.source_chunk_id == source_id]

    def clear(self) -> None:
        self._facts.clear()
        for k in self._by_type:
            self._by_type[k].clear()


# ============================================================================
# Convenience functions (maintain backward compatibility)
# ============================================================================

def extract_facts(
    evidence_chunks: list[dict[str, Any]],
    qwen_client: Any | None = None,
    domain: str = "",
) -> list[FactRecord]:
    """Convenience function: extract facts using FactMemoryV2.

    Maintains backward compatibility with V1's extract_facts().
    """
    memory = FactMemoryV2()
    return memory.extract_all(evidence_chunks, qwen_client, domain)
