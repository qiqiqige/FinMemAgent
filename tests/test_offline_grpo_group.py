from training.grpo_group import GRPOGroupBuilder
from training.offline_grpo import OfflineGRPOConfig, OfflineGRPOEvaluator
from training.reward_registry import RewardRegistry, RewardVersion


def _row(trace_id, *, scope="acme:2024", source="human_review", bad=None, clarification=False):
    row = {
        "trace_id": trace_id,
        "prompt_hash": "prompt-1",
        "retrieval_snapshot_id": "snapshot-1",
        "scope_key": scope,
        "action_sequence": [{"action_type": "search_bm25"}, {"action_type": "stop"}],
        "evidence_ids": ["ev-1"],
        "fact_ids": ["fact-1"],
        "source": source,
        "is_training_gold": True,
        "eligibility": "training_gold",
        "token_count": 100,
        "token_budget": 1000,
        "citation_locator_valid_rate": 1.0,
        "citation_support_score": 1.0,
        "fact_coverage": 0.8,
        "document_coverage": 0.5,
        "tool_success_rate": 1.0,
        "stop_verified": True,
        "clarification_correct": clarification,
    }
    if bad == "scope":
        row["scope_leak_rate"] = 1.0
    elif bad == "claim":
        row["unsupported_claim_count"] = 1
        row["unsupported_claim_rate"] = 1.0
    elif bad == "token":
        row["token_count"] = 2000
    return row


def test_group_builder_rejects_weak_duplicate_and_mixed_scope():
    records = [
        _row("good-1"),
        _row("good-2", clarification=True),
        _row("weak-1", source="weak_label"),
        _row("scope-2", scope="other:2024"),
        _row("good-1"),
    ]
    dataset = GRPOGroupBuilder(data_version="data-test").build(records)
    assert dataset.report.group_count == 0
    assert dataset.report.weak_label_rejected == 1
    assert dataset.report.duplicate_rejected == 1
    assert dataset.report.mixed_scope_rejected == 3


def test_offline_evaluator_is_deterministic_and_hard_gates():
    clarification = _row("clarify-1", clarification=True)
    clarification.update({"evidence_ids": [], "fact_ids": [], "action_sequence": [{"action_type": "clarify"}], "stop_completed": True, "fact_coverage": 0.0, "document_coverage": 0.0})
    records = [_row("good-1"), _row("good-2", clarification=True), clarification, _row("bad-1", bad="claim")]
    dataset = GRPOGroupBuilder().build(records)
    report = OfflineGRPOEvaluator(config=OfflineGRPOConfig(policy_version="p1")).evaluate(dataset)
    replay = OfflineGRPOEvaluator(config=OfflineGRPOConfig(policy_version="p1")).replay(dataset)
    assert report.to_dict() == replay.to_dict()
    assert report.gate_reject_count == 1
    assert report.unsupported_claim_reject_rate > 0
    assert report.clarification_reward > 0
    assert report.real_model_call is False
    assert report.real_grpo_update is False
    assert any(item.gate_pass is False for item in report.evaluations)


def test_reward_registry_fingerprint_and_rollback(tmp_path):
    registry = RewardRegistry(tmp_path / "reward")
    first = RewardVersion("reward-a", policy_version="p1", data_version="d1", config={"claim": 1})
    second = RewardVersion("reward-b", policy_version="p1", data_version="d1", config={"claim": 2})
    registry.register(first)
    registry.register(second)
    registry.activate(first.reward_id)
    registry.activate(second.reward_id)
    assert registry.active()["reward_id"] == "reward-b"
    assert registry.rollback()["reward_id"] == "reward-a"
    assert registry.get("reward-a")["fingerprint"] == first.fingerprint
