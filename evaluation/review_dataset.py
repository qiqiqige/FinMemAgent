from __future__ import annotations

"""Auditable evaluation records for datasets without question-level gold answers.

The loader keeps raw questions, weak labels, official aggregate anchors, and
human-reviewed records in one typed representation while enforcing the training
eligibility boundary described in ``docs/evaluation_review_loop_design.md``.
"""

import hashlib
import json
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class RecordKind(str, Enum):
    RAW_QUESTION = "raw_question"
    WEAK_LABEL = "weak_label"
    OFFICIAL_ANCHOR = "official_anchor"
    HUMAN_REVIEW = "human_review"


class ReviewStatus(str, Enum):
    UNREVIEWED = "unreviewed"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    ANCHORED = "anchored"


class Eligibility(str, Enum):
    EVALUATION_ONLY = "evaluation_only"
    PREFERENCE_CANDIDATE = "preference_candidate"
    AGGREGATE_ONLY = "aggregate_only"
    REVIEW_REQUIRED = "review_required"
    TRAINING_GOLD = "training_gold"


def canonical_hash(payload: Union[Mapping[str, Any], list[Any]]) -> str:
    """Return a stable SHA-256 hash for an input payload."""

    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


class EvaluationRecord(BaseModel):
    """One auditable question, prediction, or review record.

    A record can carry a model prediction and evidence without carrying a gold
    answer. The validation rules prevent aggregate anchors and weak labels from
    becoming training gold through an import shortcut.
    """

    model_config = ConfigDict(extra="allow")

    qid: str = Field(min_length=1)
    record_kind: RecordKind
    question: str = ""
    answer: str = ""
    gold_answer: Optional[str] = None
    doc_ids: list[str] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    trace: list[dict[str, Any]] = Field(default_factory=list)
    token_used: int = Field(default=0, ge=0)
    latency_ms: Optional[float] = Field(default=None, ge=0)

    source: str = Field(min_length=1)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    is_training_gold: bool = False
    eligibility: Eligibility = Eligibility.EVALUATION_ONLY
    review_status: ReviewStatus = ReviewStatus.UNREVIEWED
    reviewer_id: Optional[str] = None
    reviewed_at: Optional[str] = None
    dataset_version: str = Field(default="unversioned", min_length=1)
    input_hash: str = ""
    official_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    provenance: dict[str, Any] = Field(default_factory=dict)
    claim_labels: list[dict[str, Any]] = Field(default_factory=list)
    unit_consistent: Optional[bool] = None
    clarification_correct: Optional[bool] = None

    @field_validator("doc_ids", mode="before")
    @classmethod
    def normalize_doc_ids(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return [str(item) for item in value]

    @model_validator(mode="after")
    def enforce_provenance_boundary(self) -> "EvaluationRecord":
        if not self.input_hash:
            self.input_hash = canonical_hash(self._hash_payload())

        if self.record_kind is RecordKind.OFFICIAL_ANCHOR:
            if self.official_score is None:
                raise ValueError("official_anchor requires official_score")
            if self.is_training_gold:
                raise ValueError("official_anchor cannot be marked as training gold")
            if self.gold_answer:
                raise ValueError("official_anchor cannot contain a question-level gold answer")
            self.eligibility = Eligibility.AGGREGATE_ONLY
            self.review_status = ReviewStatus.UNREVIEWED
            return self

        if self.record_kind is not RecordKind.HUMAN_REVIEW and self.is_training_gold:
            raise ValueError("only human_review records can be marked as training gold")

        if self.record_kind is RecordKind.WEAK_LABEL:
            if self.eligibility is Eligibility.TRAINING_GOLD:
                raise ValueError("weak_label cannot use training_gold eligibility")
            if self.eligibility is Eligibility.EVALUATION_ONLY and self.confidence >= 0.8:
                self.eligibility = Eligibility.PREFERENCE_CANDIDATE

        if self.record_kind is RecordKind.RAW_QUESTION:
            self.is_training_gold = False
            self.gold_answer = None
            self.eligibility = Eligibility.EVALUATION_ONLY

        if self.is_training_gold:
            if self.record_kind is not RecordKind.HUMAN_REVIEW:
                raise ValueError("training gold requires human_review record_kind")
            if not self.gold_answer:
                raise ValueError("training gold requires gold_answer")
            if self.review_status is not ReviewStatus.APPROVED:
                raise ValueError("training gold requires approved review_status")
            self.eligibility = Eligibility.TRAINING_GOLD
        elif self.record_kind is RecordKind.HUMAN_REVIEW and self.review_status is ReviewStatus.APPROVED:
            self.eligibility = Eligibility.REVIEW_REQUIRED

        return self

    def _hash_payload(self) -> dict[str, Any]:
        return {
            "qid": self.qid,
            "record_kind": self.record_kind.value,
            "question": self.question,
            "answer": self.answer,
            "gold_answer": self.gold_answer,
            "doc_ids": self.doc_ids,
            "citations": self.citations,
            "evidence": self.evidence,
            "source": self.source,
            "confidence": self.confidence,
            "dataset_version": self.dataset_version,
            "official_score": self.official_score,
        }

    @property
    def accuracy_eligible(self) -> bool:
        return (
            self.record_kind is RecordKind.HUMAN_REVIEW
            and self.is_training_gold
            and self.review_status is ReviewStatus.APPROVED
            and bool(self.gold_answer)
        )

    @property
    def is_accuracy_eligible(self) -> bool:
        """Compatibility alias for evaluation runners and report builders."""

        return self.accuracy_eligible

    @property
    def training_eligible(self) -> bool:
        return self.accuracy_eligible and self.eligibility is Eligibility.TRAINING_GOLD

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=False)


class EvaluationDataset(BaseModel):
    """Versioned collection of records and its reproducibility manifest."""

    model_config = ConfigDict(extra="forbid")

    dataset_version: str = Field(min_length=1)
    records: list[EvaluationRecord] = Field(default_factory=list)
    input_hash: str = ""
    source_manifest: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def compute_manifest(self) -> "EvaluationDataset":
        if not self.input_hash:
            self.input_hash = canonical_hash([record._hash_payload() for record in self.records])
        if not self.source_manifest:
            self.source_manifest = self.stats()
        return self

    @property
    def accuracy_records(self) -> list[EvaluationRecord]:
        return [record for record in self.records if record.accuracy_eligible]

    @property
    def training_records(self) -> list[EvaluationRecord]:
        return [record for record in self.records if record.training_eligible]

    def stats(self) -> dict[str, Any]:
        by_kind: dict[str, int] = {}
        by_source: dict[str, int] = {}
        by_eligibility: dict[str, int] = {}
        for record in self.records:
            by_kind[record.record_kind.value] = by_kind.get(record.record_kind.value, 0) + 1
            by_source[record.source] = by_source.get(record.source, 0) + 1
            by_eligibility[record.eligibility.value] = by_eligibility.get(record.eligibility.value, 0) + 1
        return {
            "records": len(self.records),
            "record_kind": by_kind,
            "source": by_source,
            "eligibility": by_eligibility,
            "accuracy_eligible_count": len(self.accuracy_records),
            "training_eligible_count": len(self.training_records),
            "dataset_version": self.dataset_version,
            "input_hash": self.input_hash,
        }

    @property
    def eligibility_summary(self) -> dict[str, int]:
        return dict(self.stats()["eligibility"])

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset_version": self.dataset_version,
            "input_hash": self.input_hash,
            "source_manifest": self.source_manifest,
            "records": [record.as_dict() for record in self.records],
        }


def _infer_record_kind(row: Mapping[str, Any]) -> RecordKind:
    explicit = row.get("record_kind") or row.get("kind")
    if explicit:
        return RecordKind(str(explicit))
    if row.get("official_score") is not None or row.get("record_type") == "official":
        return RecordKind.OFFICIAL_ANCHOR
    if row.get("review_status") or row.get("reviewer_id") or row.get("gold_answer"):
        return RecordKind.HUMAN_REVIEW
    if row.get("source", "").lower().startswith(("deepseek", "weak")):
        return RecordKind.WEAK_LABEL
    if row.get("confidence") is not None and row.get("answer"):
        return RecordKind.WEAK_LABEL
    return RecordKind.RAW_QUESTION


def normalize_record(
    row: Mapping[str, Any],
    *,
    dataset_version: str = "unversioned",
    default_source: Optional[str] = None,
) -> EvaluationRecord:
    """Normalize legacy rows while preserving their provenance fields."""

    payload = dict(row)
    record_kind = _infer_record_kind(payload)
    qid = str(payload.get("qid") or payload.get("question_id") or payload.get("id") or "")
    if not qid:
        raise ValueError("evaluation record requires qid or question_id")

    source = str(payload.get("source") or default_source or record_kind.value)
    answer = str(
        payload.get("answer")
        or payload.get("prediction")
        or payload.get("label")
        or payload.get("final_answer")
        or ""
    ).strip()
    confidence = payload.get("confidence", 0.0)
    if confidence is None:
        confidence = 0.0

    if record_kind is RecordKind.OFFICIAL_ANCHOR:
        payload["eligibility"] = Eligibility.AGGREGATE_ONLY.value

    if record_kind is RecordKind.WEAK_LABEL and "eligibility" not in payload:
        payload["eligibility"] = (
            Eligibility.PREFERENCE_CANDIDATE.value if float(confidence) >= 0.8 else Eligibility.EVALUATION_ONLY.value
        )

    payload.update(
        {
            "qid": qid,
            "record_kind": record_kind,
            "source": source,
            "answer": answer,
            "confidence": confidence,
            "dataset_version": str(payload.get("dataset_version") or dataset_version),
        }
    )
    return EvaluationRecord.model_validate(payload)


def build_dataset(
    rows: Iterable[Mapping[str, Any]],
    *,
    dataset_version: str,
    default_source: Optional[str] = None,
) -> EvaluationDataset:
    records = [
        normalize_record(row, dataset_version=dataset_version, default_source=default_source)
        for row in rows
    ]
    return EvaluationDataset(dataset_version=dataset_version, records=records)


def _rows_from_json_payload(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [dict(row) for row in payload]
    if isinstance(payload, dict) and isinstance(payload.get("records"), list):
        return [dict(row) for row in payload["records"]]
    if isinstance(payload, dict):
        rows: list[dict[str, Any]] = []
        for qid, row in payload.items():
            if not isinstance(row, Mapping):
                row = {"answer": row}
            item = dict(row)
            item.setdefault("qid", qid)
            rows.append(item)
        return rows
    raise ValueError("evaluation input must be a list or object")


def load_dataset(
    path: Union[str, Path],
    *,
    dataset_version: Optional[str] = None,
    default_source: Optional[str] = None,
) -> EvaluationDataset:
    """Load JSONL or JSON evaluation records and compute a reproducibility hash."""

    source_path = Path(path)
    if not source_path.exists():
        raise FileNotFoundError(source_path)
    version = dataset_version or source_path.stem
    if source_path.suffix.lower() == ".jsonl":
        rows = [
            json.loads(line)
            for line in source_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    elif source_path.suffix.lower() == ".json":
        rows = _rows_from_json_payload(json.loads(source_path.read_text(encoding="utf-8")))
    else:
        raise ValueError("evaluation input must use .json or .jsonl")
    dataset = build_dataset(rows, dataset_version=version, default_source=default_source)
    dataset.source_manifest.update({"path": str(source_path), "file_hash": hashlib.sha256(source_path.read_bytes()).hexdigest()})
    return dataset


def load_evaluation_records(
    path: Union[str, Path],
    *,
    dataset_version: Optional[str] = None,
    default_source: Optional[str] = None,
) -> EvaluationDataset:
    """Public compatibility name used by evaluation runners."""

    return load_dataset(path, dataset_version=dataset_version, default_source=default_source)


def write_jsonl(dataset: EvaluationDataset, path: Union[str, Path]) -> None:
    """Write one normalized record per JSONL line."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "".join(json.dumps(record.as_dict(), ensure_ascii=False, sort_keys=True) + "\n" for record in dataset.records),
        encoding="utf-8",
    )


def write_json(dataset: EvaluationDataset, path: Union[str, Path]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(dataset.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


__all__ = [
    "Eligibility",
    "EvaluationDataset",
    "EvaluationRecord",
    "RecordKind",
    "ReviewStatus",
    "build_dataset",
    "canonical_hash",
    "load_dataset",
    "load_evaluation_records",
    "normalize_record",
    "write_json",
    "write_jsonl",
]
