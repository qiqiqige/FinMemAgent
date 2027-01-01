from __future__ import annotations

import json

from training.preference_builder import PreferenceDatasetBuilder
from training.preference_contracts import PreferenceCandidate, PreferencePair
from training.preference_gate import PreferenceGate


def _candidate(candidate_id: str, *, quality: bool = True, scope: str = "acme|2025", snapshot: str = "snap-1") -> PreferenceCandidate:
    return PreferenceCandidate(
        candidate_id=candidate_id,
        action_sequence=[{"action_type": "search_bm25"}, {"action_type": "stop"}],
        evidence_ids=["doc-a:p1:e1"],
        fact_ids=["fact-revenue"],
        scope_key=scope,
        retrieval_snapshot_id=snapshot,
        token_count=400,
        token_budget=1000,
        latency_ms=120,
        citation_support_score=1.0 if quality else 0.4,
        citation_locator_valid_rate=1.0 if quality else 0.5,
        unsupported_claim_count=0 if quality else 1,
        stop_completed=quality,
    )


def _pair(**kwargs) -> PreferencePair:
    payload = {
        "pair_id": "pair-1",
        "prompt_hash": "prompt-1",
        "task_type": "financial_qa",
        "chosen": _candidate("chosen"),
        "rejected": _candidate("rejected", quality=False),
        "source": "human_review",
        "confidence": 0.95,
        "is_training_gold": True,
        "eligibility": "training_gold",
        "retrieval_snapshot_id": "snap-1",
    }
    payload.update(kwargs)
    return PreferencePair(**payload)


def test_preference_pair_roundtrip_and_alignment():
    pair = _pair()
    restored = PreferencePair.from_dict(pair.to_dict())
    assert restored.aligned is True
    assert restored.chosen.fact_ids == ["fact-revenue"]
    assert restored.to_dict()["rejected"]["candidate_id"] == "rejected"


def test_gate_accepts_reviewed_pair_with_diagnostic_rejected():
    result = PreferenceGate().evaluate(_pair())
    assert result.eligible is True
    assert result.chosen_pass is True
    assert result.rejected_diagnostic_pass is True


def test_weak_label_is_rejected_from_training():
    pair = _pair(source="weak_label", is_training_gold=False, eligibility="analysis_only")
    result = PreferenceGate().evaluate(pair)
    assert result.eligible is False
    assert "label_not_training_gold" in result.reason_codes


def test_chosen_quality_gate_rejects_unsupported_claims():
    chosen = _candidate("chosen", quality=False)
    result = PreferenceGate().evaluate(_pair(chosen=chosen))
    assert result.eligible is False
    assert result.chosen_pass is False
    assert "chosen_support_gate_failed" in result.reason_codes
    assert "chosen_unsupported_claim" in result.reason_codes


def test_scope_or_snapshot_mismatch_is_rejected():
    pair = _pair(rejected=_candidate("rejected", scope="other|2025"))
    result = PreferenceGate().evaluate(pair)
    assert result.eligible is False
    assert "pair_not_aligned" in result.reason_codes

    pair = _pair(retrieval_snapshot_id="snap-2")
    result = PreferenceGate().evaluate(pair)
    assert result.eligible is False
    assert "retrieval_snapshot_missing" in result.reason_codes


def test_builder_filters_duplicates_and_writes_dpo_and_kto(tmp_path):
    good = _pair().to_dict()
    weak = _pair(pair_id="weak", source="official_anchor", is_training_gold=False, eligibility="analysis_only").to_dict()
    dataset = PreferenceDatasetBuilder(dataset_version="exp013-v1").build([good, good, weak])
    summary = dataset.summary()
    assert summary["pair_count"] == 3
    assert summary["eligible_pair_count"] == 1
    assert summary["duplicate_rejected"] == 1
    assert summary["weak_label_rejected"] == 1

    dpo_path = dataset.write_jsonl(tmp_path / "dpo.jsonl", loss_type="dpo")
    kto_path = dataset.write_jsonl(tmp_path / "kto.jsonl", loss_type="kto")
    dpo_rows = [json.loads(line) for line in dpo_path.read_text(encoding="utf-8").splitlines()]
    kto_rows = [json.loads(line) for line in kto_path.read_text(encoding="utf-8").splitlines()]
    assert len(dpo_rows) == len(kto_rows) == 1
    assert "chosen" in dpo_rows[0] and "rejected" in dpo_rows[0]
    assert kto_rows[0]["label"] is True


def test_rejected_scope_leak_is_diagnostic_failure():
    rejected = _candidate("rejected")
    rejected.scope_leak_rate = 0.2
    result = PreferenceGate().evaluate(_pair(rejected=rejected))
    assert result.eligible is False
    assert result.rejected_diagnostic_pass is False
    assert "rejected_scope_leak" in result.reason_codes
