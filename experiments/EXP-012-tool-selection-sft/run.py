from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
FIXTURE = ROOT / "data" / "trajectories.json"
RESULT = ROOT / "results" / "smoke-report.json"
DATASET = ROOT / "results" / "tool_action_sft.jsonl"


def main() -> int:
    from training.shadow_policy import ShadowPolicyEvaluator, build_lora_dry_run_config
    from training.tool_action_dataset import ToolActionDatasetBuilder
    from training.trajectory_validator import TrajectoryValidator

    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    validator = TrajectoryValidator()
    validations = [validator.validate(record) for record in records]
    dataset = ToolActionDatasetBuilder(
        dataset_version="exp012-tool-action-sft-v1",
        allowed_actions=["search_bm25", "search_structured", "verify_citation", "stop"],
    ).build(records)
    dataset.write_jsonl(DATASET)
    shadow_records = json.loads(json.dumps(records, ensure_ascii=False))
    for action in shadow_records[0].get("actions", []):
        if action.get("action_type") == "stop":
            action["evidence"] = [{"evidence_id": "doc-a:e1", "citation": {"locator": "doc-a:e1", "page": 2}}]
    shadow = ShadowPolicyEvaluator().evaluate(shadow_records[:2])
    dry_run = build_lora_dry_run_config(
        base_model="Qwen/Qwen3-0.6B",
        output_dir="experiments/EXP-012-tool-selection-sft/checkpoints",
        max_steps=1,
    )
    report = {
        "dataset_version": "exp012-tool-selection-sft-v1",
        "source": "synthetic_fixture",
        "validation": {
            "record_count": len(records),
            "valid_count": sum(item.valid for item in validations),
            "eligible_count": sum(item.eligible for item in validations),
            "training_gold_count": sum(item.is_training_gold for item in validations),
            "weak_label_rejected": not validations[2].eligible,
        },
        "dataset": dataset.summary(),
        "shadow": {
            "trajectory_count": shadow["trajectory_count"],
            "action_count": shadow["action_count"],
            "valid_action_rate": shadow["valid_action_rate"],
            "stop_correctness": shadow["stop_correctness"],
            "citation_gate_pass_rate": shadow["citation_gate_pass_rate"],
            "token_gate_pass_rate": shadow["token_gate_pass_rate"],
            "scope_gate_pass_rate": shadow["scope_gate_pass_rate"],
        },
        "dry_run": dry_run,
        "accuracy": None,
        "qps": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic trajectory smoke only",
            "No final answer training or real model call was executed",
            "Weak labels remain analysis-only",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
