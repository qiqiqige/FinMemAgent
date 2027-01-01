import json
from pathlib import Path

from training.grpo_group import GRPOGroupBuilder
from training.offline_grpo import OfflineGRPOConfig, OfflineGRPOEvaluator


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "experiments" / "EXP-014-grpo-evidence-gate" / "data" / "trajectories.json"


def _records():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_exp014_fixture_contains_required_gate_cases():
    records = _records()
    traces = {item["trace_id"] for item in records}
    assert {"trace-good-001", "trace-citation-bad-001", "trace-scope-leak-001", "trace-unsupported-001", "trace-budget-001", "trace-clarify-001"}.issubset(traces)
    assert sum(item["source"] == "weak_label" for item in records) == 1


def test_exp014_group_builder_rejects_weak_and_mixed_scope_inputs():
    dataset = GRPOGroupBuilder(data_version="exp014-test-v1").build(_records())
    assert dataset.report.input_count == 9
    assert dataset.report.group_count == 5
    assert dataset.report.eligible_trajectory_count == 6
    assert dataset.report.weak_label_rejected == 1
    assert dataset.report.mixed_scope_rejected == 2


def test_exp014_offline_evaluator_enforces_hard_evidence_gates():
    dataset = GRPOGroupBuilder(data_version="exp014-test-v1").build(_records())
    report = OfflineGRPOEvaluator(
        config=OfflineGRPOConfig(
            policy_version="p-exp014",
            data_version="exp014-test-v1",
            reward_version="r-exp014",
            max_token_budget=1000,
        )
    ).evaluate(dataset)
    assert report.group_count == 5
    assert report.gate_reject_count == 4
    assert report.unsupported_claim_reject_rate > 0
    assert report.scope_leak_reject_rate > 0
    assert report.clarification_reward > 0
    assert report.real_model_call is False
    assert report.real_grpo_update is False
    assert any("token_budget_exceeded" in item.gate_reasons for item in report.evaluations)


def test_exp014_report_is_replay_deterministic():
    dataset = GRPOGroupBuilder(data_version="exp014-test-v1").build(_records())
    evaluator = OfflineGRPOEvaluator(config=OfflineGRPOConfig(data_version="exp014-test-v1"))
    first = evaluator.evaluate(dataset).to_dict()
    second = evaluator.replay(dataset).to_dict()
    assert first == second
