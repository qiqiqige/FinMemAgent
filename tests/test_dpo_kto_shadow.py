from __future__ import annotations

import json

from training.policy_registry import PolicyRegistry, PolicyVersion, stable_fingerprint
from training.preference_builder import PreferenceDatasetBuilder
from training.preference_contracts import PreferenceCandidate, PreferencePair
from training.preference_formatter import PreferenceFormatter
from training.preference_gate import PreferenceGate
from training.preference_shadow import ShadowPreferencePolicy


def _candidate(candidate_id: str, *, evidence: bool = True, scope_leak: float = 0.0, unsupported: int = 0) -> PreferenceCandidate:
    return PreferenceCandidate(
        candidate_id=candidate_id,
        action_sequence=[{"action_type": "search_bm25"}, {"action_type": "stop"}],
        evidence_ids=["doc-1:e1"] if evidence else [],
        fact_ids=["fact-1"] if evidence else [],
        scope_key="company-a:2024",
        retrieval_snapshot_id="snapshot-1",
        token_count=500,
        token_budget=1000,
        latency_ms=100,
        unsupported_claim_count=unsupported,
        citation_support_score=1.0 if evidence else 0.0,
        citation_locator_valid_rate=1.0 if evidence else 0.0,
        scope_leak_rate=scope_leak,
        stop_completed=True,
    )


def _pair(*, source: str = "human_review", gold: bool = True, chosen=None, pair_id: str = "pair-1") -> PreferencePair:
    return PreferencePair(
        pair_id=pair_id,
        prompt_hash="prompt-1",
        task_type="comparison",
        source=source,
        is_training_gold=gold,
        eligibility="training_gold" if gold else "analysis_only",
        retrieval_snapshot_id="snapshot-1",
        metadata={"prompt": "比较收入"},
        chosen=chosen or _candidate("chosen"),
        rejected=_candidate("rejected", evidence=False),
    )


def test_preference_pair_alignment_and_roundtrip():
    pair = _pair()
    restored = PreferencePair.from_dict(pair.to_dict())
    assert restored.aligned is True
    assert restored.chosen.candidate_id == "chosen"
    assert restored.rejected.action_types[-1] == "stop"


def test_preference_gate_rejects_weak_label_and_chosen_scope_leak():
    weak = _pair(source="weak_label", gold=False)
    result = PreferenceGate().evaluate(weak)
    assert result.eligible is False
    assert "label_not_training_gold" in result.reason_codes

    leaking = _pair(chosen=_candidate("chosen", scope_leak=0.2))
    leaking_result = PreferenceGate().evaluate(leaking)
    assert leaking_result.eligible is False
    assert "chosen_scope_leak" in leaking_result.reason_codes


def test_builder_keeps_only_reviewed_pairs_and_reports_reasons():
    good = _pair().to_dict()
    weak = _pair(source="weak_label", gold=False, pair_id="pair-weak").to_dict()
    failed = _pair(chosen=_candidate("chosen", evidence=False), pair_id="pair-failed").to_dict()
    dataset = PreferenceDatasetBuilder(dataset_version="test-v1").build([good, weak, failed])
    summary = dataset.summary()
    assert summary["pair_count"] == 3
    assert summary["eligible_pair_count"] == 1
    assert summary["weak_label_rejected"] == 1
    assert summary["chosen_gate_failed"] == 1


def test_dpo_and_kto_formatters_produce_expected_rows(tmp_path):
    pair = _pair()
    dpo_rows = PreferenceFormatter("dpo").format_pairs([pair])
    kto_rows = PreferenceFormatter("kto").format_pairs([pair])
    assert len(dpo_rows) == 1
    assert dpo_rows[0].to_dict()["chosen"]
    assert dpo_rows[0].to_dict()["rejected"]
    assert len(kto_rows) == 2
    assert {row.to_dict()["label"] for row in kto_rows} == {True, False}
    target = tmp_path / "pairs.jsonl"
    result = PreferenceFormatter("dpo").write_jsonl([pair], target)
    assert result["example_count"] == 1
    assert len(target.read_text(encoding="utf-8").splitlines()) == 1


def test_policy_registry_fingerprint_active_and_rollback(tmp_path):
    registry = PolicyRegistry(tmp_path / "registry")
    first = PolicyVersion(policy_id="policy-v1", base_model="Qwen/Qwen3-0.6B", created_at="2027-01-01T00:00:00Z")
    second = PolicyVersion(policy_id="policy-v2", base_model="Qwen/Qwen3-0.6B", algorithm="kto", created_at="2027-01-01T00:00:01Z")
    registry.register_policy(first)
    registry.register_policy(second)
    registry.activate("policy-v1")
    registry.activate("policy-v2")
    assert registry.active()["policy_id"] == "policy-v2"
    assert stable_fingerprint({"a": 1}) == stable_fingerprint({"a": 1})
    restored = registry.rollback()
    assert restored["policy_id"] == "policy-v1"


def test_shadow_policy_falls_back_when_chosen_gate_fails_and_is_deterministic():
    pair = _pair(chosen=_candidate("chosen", evidence=False))
    evaluator = ShadowPreferencePolicy(policy_version="shadow-v1")
    first = evaluator.evaluate([pair])
    second = evaluator.evaluate([pair])
    assert first == second
    assert first["fallback_count"] == 1
    assert first["evidence_gate_pass_rate"] == 0.0
    assert first["real_model_call"] is False




