from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

FIXTURE = ROOT / "data" / "trajectories.json"
RESULT = ROOT / "results" / "smoke-report.json"
REPLAY = ROOT / "results" / "replay.jsonl"
REGISTRY_ROOT = ROOT / "results" / "reward-registry"


def main() -> int:
    from training.grpo_group import GRPOGroupBuilder
    from training.offline_grpo import OfflineGRPOConfig, OfflineGRPOEvaluator
    from training.policy_registry import stable_fingerprint
    from training.reward_registry import RewardRegistry, RewardVersion

    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data_version = "exp014-grpo-fixture-v1"
    reward_version = "evidence-gate-reward-v1"
    policy_version = "exp014-rule-offline-grpo-v1"

    dataset = GRPOGroupBuilder(data_version=data_version).build(records)
    REPLAY.parent.mkdir(parents=True, exist_ok=True)
    REPLAY.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in dataset.to_replay_rows()),
        encoding="utf-8",
    )

    config = {
        "max_token_budget": 1000,
        "evidence_quality_gate": True,
        "real_model_call": False,
        "real_grpo_update": False,
    }
    if REGISTRY_ROOT.exists():
        shutil.rmtree(REGISTRY_ROOT)
    registry = RewardRegistry(REGISTRY_ROOT)
    reward = RewardVersion(
        reward_id=reward_version,
        policy_version=policy_version,
        data_version=data_version,
        config=config,
        created_at="2027-01-01T00:00:00+00:00",
    )
    reward_record = registry.register(reward)
    registry.activate(reward.reward_id)

    evaluator = OfflineGRPOEvaluator(
        config=OfflineGRPOConfig(
            policy_version=policy_version,
            data_version=data_version,
            reward_version=reward_version,
            real_model_call=False,
            real_grpo_update=False,
            max_token_budget=1000,
        )
    )
    report = evaluator.evaluate(dataset)
    payload = report.to_dict()
    payload.update(
        {
            "source": "synthetic_fixture",
            "group_builder": dataset.summary(),
            "reward_registry": {
                "reward_id": reward.reward_id,
                "reward_fingerprint": reward.fingerprint,
                "record_fingerprint": reward_record["fingerprint"],
                "active_reward_id": registry.active()["reward_id"] if registry.active() else None,
                "records_count": len(registry.list_records()),
                "config_fingerprint": stable_fingerprint(config),
            },
            "dry_run": {
                "mode": "offline-smoke",
                "base_model": "Qwen/Qwen3-0.6B",
                "evidence_quality_gate": True,
                "real_model_call": False,
                "real_grpo_update": False,
            },
            "accuracy": None,
            "qps": None,
            "p95_latency_ms": None,
            "gpu_deployment": None,
            "notes": [
                "Synthetic offline trajectory smoke only",
                "Hard evidence gates reject unsupported claim, scope leak, invalid citation and token overflow",
                "No GRPO weight update or real model call was executed",
            ],
        }
    )
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
