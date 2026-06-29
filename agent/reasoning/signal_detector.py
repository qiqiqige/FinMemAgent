"""确定性信号检测模块，用于证据与选项的匹配。

纯规则匹配——零 LLM 调用、零 Token 消耗。
检测选项文本与证据块之间的数值/日期/条款/实体匹配，
用于提升或降低置信度评分。

Deterministic signal detection for evidence-option matching.
Pure rule-based matching — zero LLM calls, zero token consumption.
Detects numeric/date/clause/entity matches between option text and
evidence chunks to boost or penalize confidence scores.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class SignalMatch:
    """A detected signal between an option and evidence text."""
    signal_type: str  # "numeric" | "date" | "clause" | "entity" | "contradiction"
    strength: float   # -1.0 (contradiction) to 1.0 (strong support)
    evidence_chunk_id: str
    matched_text: str


# ---------------------------------------------------------------------------
# 预编译的正则模式
# ---------------------------------------------------------------------------

_RE_AMOUNT = re.compile(
    r"\d+(?:\.\d+)?\s*(?:亿|万|千|百)?\s*(?:元|美元|港元|人民币|[%%％])"
)
_RE_YEAR = re.compile(r"\b(20\d{2})\s*年(?:度|末|初)?")
_RE_CLAUSE = re.compile(r"第[一二三四五六七八九十百千万\d]+条")
_RE_SECTION = re.compile(r"第[一二三四五六七八九十百千万\d]+节|Section\s+\d+")


def _extract_amounts(text: str) -> set[str]:
    return set(m.group(0) for m in _RE_AMOUNT.finditer(text))


def _extract_years(text: str) -> set[str]:
    return set(m.group(1) for m in _RE_YEAR.finditer(text))


def _extract_clauses(text: str) -> set[str]:
    clauses = set(m.group(0) for m in _RE_CLAUSE.finditer(text))
    clauses.update(m.group(0) for m in _RE_SECTION.finditer(text))
    return clauses


# ---------------------------------------------------------------------------
# 信号检测器
# ---------------------------------------------------------------------------


class SignalDetector:
    """Rule-based signal detector — no LLM, no tokens."""

    def detect(
        self,
        option_text: str,
        evidence_chunks: list[str],
        chunk_ids: list[str] | None = None,
    ) -> list[SignalMatch]:
        """Scan evidence chunks for signals matching/contradicting the option.

        Args:
            option_text: The option statement to verify.
            evidence_chunks: List of evidence text strings.
            chunk_ids: Optional parallel list of chunk IDs. If None, uses
                       indices like "[0]", "[1]" etc.

        Returns:
            List of detected signals.
        """
        if chunk_ids is None:
            chunk_ids = [f"[{i}]" for i in range(len(evidence_chunks))]

        signals: list[SignalMatch] = []

        opt_amounts = _extract_amounts(option_text)
        opt_years = _extract_years(option_text)
        opt_clauses = _extract_clauses(option_text)

        combined_evidence = " ".join(evidence_chunks)
        ev_amounts = _extract_amounts(combined_evidence)
        ev_years = _extract_years(combined_evidence)
        ev_clauses = _extract_clauses(combined_evidence)

        # ① 数值精确匹配
        if opt_amounts and opt_amounts & ev_amounts:
            matched = opt_amounts & ev_amounts
            for chunk_text, cid in zip(evidence_chunks, chunk_ids):
                for amt in matched:
                    if amt in chunk_text:
                        signals.append(SignalMatch(
                            signal_type="numeric", strength=1.0,
                            evidence_chunk_id=cid, matched_text=amt,
                        ))
                        break

        # ② 年份匹配
        if opt_years and opt_years & ev_years:
            matched_years = opt_years & ev_years
            for chunk_text, cid in zip(evidence_chunks, chunk_ids):
                for yr in matched_years:
                    if yr in chunk_text:
                        signals.append(SignalMatch(
                            signal_type="date", strength=1.0,
                            evidence_chunk_id=cid, matched_text=f"{yr}年",
                        ))
                        break

        # ③ 条款/章节匹配（权重最高）
        if opt_clauses and opt_clauses & ev_clauses:
            matched_clauses = opt_clauses & ev_clauses
            for chunk_text, cid in zip(evidence_chunks, chunk_ids):
                for cl in matched_clauses:
                    if cl in chunk_text:
                        signals.append(SignalMatch(
                            signal_type="clause", strength=1.0,
                            evidence_chunk_id=cid, matched_text=cl,
                        ))
                        break

        # ④ 实体匹配 — 长子串重叠检测
        for i in range(len(option_text) - 5):
            substr = option_text[i:i + 8]
            if len(substr) >= 5:
                for chunk_text, cid in zip(evidence_chunks, chunk_ids):
                    if substr in chunk_text:
                        signals.append(SignalMatch(
                            signal_type="entity", strength=0.8,
                            evidence_chunk_id=cid, matched_text=substr,
                        ))
                        break
                if signals and signals[-1].signal_type == "entity":
                    break

        # ⑤ 矛盾信号检测
        if opt_amounts and ev_amounts and not (opt_amounts & ev_amounts):
            signals.append(SignalMatch(
                signal_type="contradiction", strength=-1.0,
                evidence_chunk_id="",
                matched_text=f"option={opt_amounts} vs evidence={ev_amounts}",
            ))

        return signals

    def adjust_confidence(
        self,
        original: float,
        signals: list[SignalMatch],
    ) -> float:
        """Adjust confidence based on detected signals.

        Weights (cumulative, capped at 0.95):
          - numeric exact match: +0.10
          - date/year match:     +0.08
          - clause match:        +0.12 (strongest — structural)
          - entity match:        +0.08
          - contradiction:       -0.20
        """
        boost = 0.0
        signal_types_seen: set[str] = set()

        for sig in signals:
            if sig.signal_type in signal_types_seen:
                continue
            signal_types_seen.add(sig.signal_type)

            if sig.signal_type == "numeric":
                boost += 0.10
            elif sig.signal_type == "date":
                boost += 0.08
            elif sig.signal_type == "clause":
                boost += 0.12
            elif sig.signal_type == "entity":
                boost += 0.08
            elif sig.signal_type == "contradiction":
                boost -= 0.20

        return max(0.0, min(0.95, original + boost))
