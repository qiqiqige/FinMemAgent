from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
FIXTURE = ROOT / "data" / "preferences.json"
RESULT = ROOT / "results" / "smoke-report.json"
DPO_DATASET = ROOT / "results" / "preferences_dpo.jsonl"
KTO_DATASET = ROOT / "results" / "preferences_kto.jsonl"
REGISTRY_ROOT = ROOT / "results" / "registry"


def main() -> int:
    from training.policy_registry import PolicyRegistry, PolicyVersion, stable_fingerprint
    from training.preference_builder import PreferenceDatasetBuilder
    from training.preference_formatter import PreferenceFormatter
    from training.preference_shadow import PreferenceShadowConfig, ShadowPreferencePolicy

    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    dataset_version = "exp013-preference-v1"
    dataset = PreferenceDatasetBuilder(dataset_version=dataset_version).build(records)
    accepted = dataset.pairs
    dpo = PreferenceFormatter("dpo")
    kto = PreferenceFormatter("kto")
    dpo.write_jsonl(accepted, DPO_DATASET)
    kto.write_jsonl(accepted, KTO_DATASET)

    registry = PolicyRegistry(REGISTRY_ROOT)
    config = {
        "base_model": "Qwen/Qwen3-0.6B",
        "adapter": "peft_lora",
        "loss_types": ["dpo", "kto"],
        "evidence_quality_gate": True,
        "real_model_call": False,
    }
    policy = PolicyVersion(
        policy_id="exp013-rule-shadow-v1",
        base_model="Qwen/Qwen3-0.6B",
        adapter="peft_lora",
        algorithm="dpo_kto_shadow",
        data_version=dataset_version,
        reward_version="evidence-gate-v1",
        config_hash=stable_fingerprint(config),
        created_at="2027-01-01T00:00:00+00:00",
    )
    policy_record = registry.register_policy(policy)
    registry.register_data({"dataset_version": dataset_version, "pair_count": len(accepted)}, version=dataset_version)
    registry.register_config(config, version="exp013-config-v1")
    registry.activate(policy.policy_id)

    shadow = ShadowPreferencePolicy(
        policy_version=policy.policy_id,
        config=PreferenceShadowConfig(real_model_call=False),
    ).evaluate(accepted)
    report = {
        "dataset_version": dataset_version,
        "source": "synthetic_fixture",
        "dataset": dataset.summary(),
        "formatted": {
            "dpo_example_count": len(dpo.format_pairs(accepted)),
            "kto_example_count": len(kto.format_pairs(accepted)),
            "dpo_path": str(DPO_DATASET.relative_to(REPO_ROOT)),
            "kto_path": str(KTO_DATASET.relative_to(REPO_ROOT)),
        },
        "policy_registry": {
            "policy_id": policy.policy_id,
            "policy_fingerprint": policy.fingerprint,
            "active_policy_id": registry.active()["policy_id"] if registry.active() else None,
            "records_count": len(registry.list_records()),
            "policy_record_fingerprint": policy_record["fingerprint"],
        },
        "shadow": shadow,
        "dry_run": {
            "mode": "dry-run",
            "base_model": "Qwen/Qwen3-0.6B",
            "adapter": "peft_lora",
            "evidence_quality_gate": True,
            "real_model_call": False,
        },
        "accuracy": None,
        "qps": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic preference-pair smoke only",
            "Weak labels and official anchors are excluded from training eligibility",
            "No DPO/KTO weight update or real model call was executed",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
