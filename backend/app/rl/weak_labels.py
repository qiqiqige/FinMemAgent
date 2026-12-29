from __future__ import annotations

"""Weak-label handling for a dataset without verified question-level answers."""

from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class WeakLabel:
    qid: str
    answer: str
    source: str
    confidence: float
    is_training_gold: bool = False
    official_score: Optional[float] = None

    @property
    def eligibility(self) -> str:
        if self.official_score is not None:
            return "aggregate_only"
        if self.confidence >= 0.8:
            return "preference_candidate"
        return "evaluation_only"

    def as_dict(self) -> dict[str, Any]:
        return {
            "qid": self.qid,
            "answer": self.answer,
            "source": self.source,
            "confidence": self.confidence,
            "is_training_gold": self.is_training_gold,
            "eligibility": self.eligibility,
            "official_score": self.official_score,
        }


def normalize_weak_label(row: dict[str, Any], source: str = "deepseek_review") -> WeakLabel:
    qid = str(row.get("qid") or row.get("question_id") or "")
    answer = str(row.get("answer") or row.get("label") or row.get("final_answer") or "").strip()
    if not qid or not answer:
        raise ValueError("weak label requires qid and answer")
    confidence = float(row.get("confidence", 0.35))
    return WeakLabel(
        qid=qid,
        answer=answer,
        source=str(row.get("source") or source),
        confidence=max(0.0, min(1.0, confidence)),
        is_training_gold=bool(row.get("is_training_gold", False)),
        official_score=float(row["official_score"]) if row.get("official_score") is not None else None,
    )


def weak_label_eligibility(label: WeakLabel, minimum_confidence: float = 0.8) -> str:
    if label.official_score is not None:
        return "aggregate_only"
    if label.confidence >= minimum_confidence:
        return "preference_candidate"
    return "evaluation_only"
