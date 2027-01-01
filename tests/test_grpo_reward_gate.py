from training.evidence_reward_gate import EvidenceGateConfig, EvidenceRewardGate
from training.grpo_reward import GRPORewardCalculator


def _good():
    return {
        "trace_id": "trace-good",
        "question_hash": "q-1",
        "evidence_ids": ["doc-a:e1"],
        "fact_coverage": 1.0,
        "document_coverage": 1.0,
        "citation_locator_valid_rate": 1.0,
        "citation_support_rate": 1.0,
        "token_count": 400,
        "token_budget": 1000,
        "latency_ms": 100,
        "tool_success_rate": 1.0,
        "actions": [
            {"action_type": "verify_citation", "result_status": "succeeded"},
            {"action_type": "stop", "evidence_quality_gate": True, "result_status": "succeeded"},
        ],
    }


def test_good_trajectory_has_positive_soft_reward_and_passes_gate():
    result = GRPORewardCalculator().calculate(_good())
    assert result.gate_pass
    assert result.reward == result.soft_reward
    assert result.reward > 0


def test_unsupported_claim_is_hard_rejection_even_with_positive_components():
    bad = _good()
    bad.update({"unsupported_claim_count": 1, "fact_coverage": 1.0, "document_coverage": 1.0})
    result = GRPORewardCalculator().calculate(bad)
    assert result.hard_gate_rejected
    assert result.fallback
    assert result.reward < 0
    assert "unsupported_claim" in result.gate_reasons


def test_scope_leak_and_budget_are_hard_gates():
    bad = _good()
    bad.update({"scope_leak_rate": 0.5, "token_count": 2000, "token_budget": 1000})
    result = GRPORewardCalculator().calculate(bad)
    assert result.hard_gate_rejected
    assert {"scope_leak", "token_budget_exceeded"}.issubset(set(result.gate_reasons))


def test_clarification_can_pass_without_evidence_when_marked_correct():
    clarification = {
        "trace_id": "trace-clarify",
        "clarification_correct": True,
        "clarification_quality": 1.0,
        "actions": [{"action_type": "clarify"}, {"action_type": "stop", "stop_verified": True}],
        "token_count": 100,
        "token_budget": 1000,
    }
    result = EvidenceRewardGate(EvidenceGateConfig()).evaluate(clarification)
    assert result.passed


def test_duplicate_action_penalty_and_replay_are_deterministic():
    value = _good()
    value["actions"] = [
        {"action_type": "search_bm25", "result_status": "succeeded"},
        {"action_type": "search_bm25", "result_status": "succeeded"},
        {"action_type": "verify_citation", "result_status": "succeeded"},
        {"action_type": "stop", "evidence_quality_gate": True, "result_status": "succeeded"},
    ]
    calculator = GRPORewardCalculator()
    first = calculator.calculate(value)
    second = calculator.calculate(value)
    assert first.duplicate_action_penalty > 0
    assert first.to_dict() == second.to_dict()
