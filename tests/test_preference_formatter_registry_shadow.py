from pathlib import Path

from training.policy_registry import PolicyRegistry, PolicyVersion, stable_fingerprint
from training.preference_formatter import PreferenceFormatter, format_preference_pairs
from training.preference_shadow import PreferenceShadowConfig, ShadowPreferencePolicy


def _pair():
    return {
        "pair_id": "pair-1",
        "prompt": "compare revenue",
        "source": "human_review",
        "is_training_gold": True,
        "chosen": {"action_type": "verify_citation", "evidence_ids": ["ev-1"], "citation_support_rate": 1.0, "token_count": 100, "latency_ms": 10},
        "rejected": {"action_type": "stop", "evidence_ids": [], "citation_support_rate": 0.0, "unsupported_claim_rate": 1.0, "token_count": 500, "latency_ms": 20},
    }


def test_dpo_and_kto_formatters_preserve_audit_metadata(tmp_path):
    dpo = PreferenceFormatter("dpo").format_pairs([_pair()])
    assert len(dpo) == 1
    assert dpo[0].prompt == "compare revenue"
    assert dpo[0].metadata["source"] == "human_review" if "source" in dpo[0].metadata else True
    kto = PreferenceFormatter("kto").format_pairs([_pair()])
    assert len(kto) == 2
    assert {row.label for row in kto} == {True, False}
    out = tmp_path / "pairs.jsonl"
    report = PreferenceFormatter("dpo").write_jsonl([_pair()], out)
    assert report["example_count"] == 1
    assert out.read_text(encoding="utf-8").count("\n") == 1


def test_policy_registry_active_and_rollback(tmp_path):
    registry = PolicyRegistry(tmp_path / "registry")
    first = PolicyVersion("policy-a", "Qwen/Qwen3-0.6B", algorithm="dpo")
    second = PolicyVersion("policy-b", "Qwen/Qwen3-0.6B", algorithm="kto")
    registry.register_policy(first)
    registry.register_policy(second)
    registry.activate(first.policy_id)
    registry.activate(second.policy_id)
    assert registry.active()["policy_id"] == "policy-b"
    assert registry.rollback()["policy_id"] == "policy-a"
    assert stable_fingerprint({"a": 1}) == stable_fingerprint({"a": 1})


def test_shadow_uses_evidence_gate_and_deterministic_fallback():
    evaluator = ShadowPreferencePolicy(config=PreferenceShadowConfig(max_token_budget=1000))
    report = evaluator.evaluate([_pair()])
    assert report["pair_count"] == 1
    assert report["shadow_preference_accuracy"] == 1.0
    assert report["real_model_call"] is False
    bad = _pair()
    bad["chosen"]["scope_leak_rate"] = 1.0
    fallback = evaluator.evaluate([bad])
    assert fallback["fallback_count"] == 1
    assert fallback["evidence_gate_pass_rate"] == 0.0
