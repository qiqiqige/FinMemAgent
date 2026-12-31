from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from evaluation.quality_metrics import aggregate_quality_report
from evaluation.review_dataset import load_evaluation_records, normalize_record


FIXTURE = Path("experiments/EXP-006-evaluation-loop/data/smoke_records.jsonl")


def test_fixture_preserves_four_record_kinds_and_provenance() -> None:
    dataset = load_evaluation_records(FIXTURE, dataset_version="exp006-smoke-v1")

    assert len(dataset.records) == 4
    assert {record.record_kind.value for record in dataset.records} == {
        "raw_question",
        "weak_label",
        "official_anchor",
        "human_review",
    }
    assert len(dataset.accuracy_records) == 1
    assert len(dataset.training_records) == 1
    weak = next(record for record in dataset.records if record.qid == "weak-001")
    official = next(record for record in dataset.records if record.qid == "official-v1")
    assert weak.source == "deepseek_review"
    assert weak.confidence == 0.92
    assert weak.is_training_gold is False
    assert weak.eligibility.value == "preference_candidate"
    assert official.eligibility.value == "aggregate_only"
    assert official.official_score == 87.0


def test_weak_label_and_official_anchor_cannot_be_training_gold() -> None:
    with pytest.raises((ValidationError, ValueError)):
        normalize_record(
            {
                "qid": "weak-invalid",
                "record_kind": "weak_label",
                "question": "q",
                "answer": "A",
                "source": "deepseek_review",
                "confidence": 0.99,
                "is_training_gold": True,
                "eligibility": "training_gold",
            },
            dataset_version="exp006-test",
        )

    with pytest.raises((ValidationError, ValueError)):
        normalize_record(
            {
                "qid": "official-invalid",
                "record_kind": "official_anchor",
                "question": "aggregate score",
                "source": "official_score",
                "official_score": 87,
                "gold_answer": "A",
            },
            dataset_version="exp006-test",
        )


def test_quality_report_exposes_metrics_and_accuracy_eligibility() -> None:
    dataset = load_evaluation_records(FIXTURE, dataset_version="exp006-smoke-v1")
    report = aggregate_quality_report(
        dataset.records,
        dataset_version=dataset.dataset_version,
        input_hash=dataset.input_hash,
    )

    assert report["accuracy"]["accuracy"] == 1.0
    assert report["accuracy"]["accuracy_eligible_count"] == 1
    assert report["record_kind_breakdown"]["official_anchor"] == 1
    assert report["metrics"]["citation_locator_validity"]["value"] == 1.0
    assert report["metrics"]["p95_latency_ms"]["small_sample"] is True
    assert any("fewer than 20" in item for item in report["metrics"]["p95_latency_ms"]["limitations"])
    assert report["input_hash"]


def test_no_gold_dataset_returns_null_accuracy() -> None:
    rows = [
        {
            "qid": "weak-only",
            "record_kind": "weak_label",
            "question": "q",
            "answer": "A",
            "source": "deepseek_review",
            "confidence": 0.9,
            "is_training_gold": False,
            "eligibility": "preference_candidate",
        },
        {
            "qid": "official-only",
            "record_kind": "official_anchor",
            "question": "score",
            "source": "official_score",
            "official_score": 87,
        },
    ]
    report = aggregate_quality_report(rows, dataset_version="no-gold")

    assert report["accuracy"]["accuracy"] is None
    assert report["accuracy"]["accuracy_eligible_count"] == 0
    assert "human-reviewed training-gold" in " ".join(report["limitations"])


def test_fixture_is_valid_jsonl() -> None:
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        assert isinstance(json.loads(line), dict)
