from pathlib import Path

from scripts.train_tool_policy_lora import load_records, summarize


def test_tool_policy_smoke_dataset_is_not_training_gold() -> None:
    path = Path("experiments/EXP-005-transformers-tool-policy/data/tool_policy.sample.jsonl")
    rows = load_records(path)
    summary = summarize(rows)
    assert summary["records"] == 3
    assert summary["training_gold_records"] == 0
    assert summary["mean_rule_reward"] > 0
