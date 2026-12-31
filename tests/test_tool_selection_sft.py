from __future__ import annotations

import json

from training.shadow_policy import ShadowPolicyEvaluator, build_lora_dry_run_config
from training.tool_action_dataset import ToolActionDatasetBuilder
from training.tool_trajectory_schema import ToolAction, TrajectoryRecord
from training.trajectory_validator import TrajectoryValidator


def _good_record() -> TrajectoryRecord:
    search = ToolAction(
        trace_id="trace-1",
        thread_id="thread-1",
        step_id="step-1",
        agent_role="retrieval",
        observation_digest="obs-1",
        action_type="search_bm25",
        tool_name="search_bm25",
        arguments={"query": "营业收入", "top_k": 8},
        evidence_ids=["doc-a:e1"],
        token_budget_before=4000,
        token_budget_after=3600,
        result_status="succeeded",
    )
    stop = ToolAction(
        trace_id="trace-1",
        thread_id="thread-1",
        step_id="step-2",
        agent_role="verifier",
        action_type="stop",
        evidence_ids=["doc-a:e1"],
        result_status="succeeded",
        evidence_quality_gate=True,
        citation_locator_valid_rate=1.0,
        citation_support_rate=1.0,
        unsupported_claim_rate=0.0,
        scope_leak_rate=0.0,
        stop_reason="evidence_verified",
    )
    return TrajectoryRecord(
        trajectory_id="trajectory-1",
        question_hash="question-hash",
        dataset_version="exp012-smoke-v1",
        source="human_review",
        eligibility="training_gold",
        is_training_gold=True,
        actions=[search, stop],
        citation_locator_valid_rate=1.0,
        citation_support_rate=1.0,
        unsupported_claim_rate=0.0,
        scope_leak_rate=0.0,
        tool_success_rate=1.0,
    )


def test_schema_roundtrip_and_human_gold_gate():
    record = _good_record()
    restored = TrajectoryRecord.from_dict(record.to_dict())
    result = TrajectoryValidator().validate(restored)
    assert result.valid is True
    assert result.eligible is True
    assert result.is_training_gold is True
    assert restored.last_action is not None and restored.last_action.is_stop


def test_weak_label_cannot_be_training_gold():
    record = _good_record()
    payload = record.to_dict()
    payload["source"] = "weak_label"
    payload["is_training_gold"] = False
    payload["eligibility"] = "analysis_only"
    result = TrajectoryValidator().validate(payload)
    assert result.valid is False
    assert any(issue.code == "label_not_training_gold" for issue in result.issues)


def test_stop_action_requires_evidence_quality_gate_and_zero_unsupported_claims():
    record = _good_record()
    payload = record.to_dict()
    payload["actions"][-1]["evidence_quality_gate"] = False
    payload["actions"][-1]["unsupported_claim_rate"] = 0.25
    result = TrajectoryValidator().validate(payload)
    codes = {issue.code for issue in result.issues}
    assert "evidence_gate_missing" in codes
    assert "unsupported_stop_claim" in codes
    assert result.eligible is False


def test_failed_tool_action_requires_failure_code():
    action = ToolAction(
        trace_id="trace-2",
        thread_id="thread-2",
        step_id="step-1",
        agent_role="retrieval",
        action_type="search_vector",
        tool_name="search_vector",
        result_status="failed",
    )
    issues = TrajectoryValidator().validate_action(action)
    assert any(issue.code == "missing_failure_code" for issue in issues)


def test_dataset_builder_filters_weak_labels_and_writes_action_examples(tmp_path):
    good = _good_record().to_dict()
    weak = dict(good)
    weak["trajectory_id"] = "weak-trajectory"
    weak["source"] = "weak_label"
    weak["eligibility"] = "analysis_only"
    weak["is_training_gold"] = False
    dataset = ToolActionDatasetBuilder(
        dataset_version="exp012-sft-v1",
        allowed_actions=["search_bm25", "stop"],
    ).build([good, weak])
    assert dataset.summary()["example_count"] == 2
    assert dataset.summary()["gold_example_count"] == 2
    target = dataset.write_jsonl(tmp_path / "tool_action_sft.jsonl")
    rows = [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    assert all(row["metadata"]["source"] == "human_review" for row in rows)
    assert all("allowed_actions" in row["prompt"] for row in rows)


def test_shadow_evaluator_reports_stop_and_citation_gates():
    record = _good_record().to_dict()
    record["actions"][-1]["evidence"] = [
        {"evidence_id": "doc-a:e1", "citation": {"locator": "doc-a:e1", "page": 2}}
    ]
    report = ShadowPolicyEvaluator().evaluate([record])
    assert report["valid_action_rate"] == 1.0
    assert report["stop_correctness"] == 1.0
    assert report["citation_gate_pass_rate"] == 1.0

    invalid = _good_record().to_dict()
    invalid["actions"][-1]["evidence"] = []
    invalid["actions"][-1]["unsupported_claim_rate"] = 0.1
    invalid_report = ShadowPolicyEvaluator().evaluate([invalid])
    assert invalid_report["valid_action_rate"] < 1.0
    assert invalid_report["stop_correctness"] < 1.0


def test_lora_dry_run_config_never_requests_real_model_call():
    config = build_lora_dry_run_config(
        base_model="Qwen/Qwen3-0.6B",
        output_dir="runtime/exp012",
        max_steps=1,
    )
    assert config["mode"] == "dry-run"
    assert config["adapter"] == "peft_lora"
    assert config["evidence_quality_gate"] is True
    assert config["real_model_call"] is False
