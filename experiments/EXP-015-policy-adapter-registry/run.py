from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

FIXTURE = ROOT / "data" / "artifacts.json"
RESULT = ROOT / "results" / "smoke-report.json"
REPLAY = ROOT / "results" / "replay.json"
REGISTRY_ROOT = ROOT / "results" / "registry"


def main() -> int:
    from training.activation_manager import ActivationManager
    from training.artifact_registry import ArtifactRegistry, RegistryArtifact
    from training.policy_bundle import PolicyBundle, PolicyBundleBuilder, PolicyBundleStore
    from training.policy_registry import stable_fingerprint
    from training.registry_compatibility import CompatibilityChecker, CompatibilityRequest, replay_artifacts

    records = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if REGISTRY_ROOT.exists():
        shutil.rmtree(REGISTRY_ROOT)
    registry = ArtifactRegistry(REGISTRY_ROOT / "artifacts")
    registered = [registry.register(RegistryArtifact.from_dict(item)) for item in records]
    reward = RegistryArtifact(
        artifact_id="reward-evidence-gate-v1",
        kind="reward",
        version="evidence-gate-reward-v1",
        uri="registry://rewards/evidence-gate-v1",
        sha256="d" * 64,
        size_bytes=1024,
        base_model="Qwen/Qwen3-0.6B",
        architecture="Qwen3ForCausalLM",
        tokenizer_fingerprint="tokenizer-qwen3-v1",
        task_type="finance-tool-policy",
        source="human_review",
        lineage=["EXP-014-grpo-evidence-gate"],
    )
    registered.append(registry.register(reward))

    builder = PolicyBundleBuilder(registry)
    bundle = builder.build(
        bundle_id="bundle-tool-policy-v1",
        policy_version="policy-tool-v1",
        base_model="Qwen/Qwen3-0.6B",
        adapter_artifact_id="adapter-tool-policy-v1",
        data_artifact_id="dataset-tool-policy-v1",
        reward_artifact_id="reward-evidence-gate-v1",
        config_fingerprint=stable_fingerprint({"loss": "dpo_kto_shadow", "gate": True}),
        tokenizer_fingerprint="tokenizer-qwen3-v1",
        architecture="Qwen3ForCausalLM",
        task_type="finance-tool-policy",
        creator="exp015",
    )
    bundle_store = PolicyBundleStore(REGISTRY_ROOT / "bundles")
    bundle_store.register(bundle)
    manager = ActivationManager(REGISTRY_ROOT / "activation", enabled=True)
    request = CompatibilityRequest(
        base_model="Qwen/Qwen3-0.6B",
        architecture="Qwen3ForCausalLM",
        tokenizer_fingerprint="tokenizer-qwen3-v1",
        task_type="finance-tool-policy",
        evidence_reward_version="evidence-gate-reward-v1",
    )
    activated = manager.activate(bundle, request=request, artifacts=registry)

    bundle_v2 = builder.build(
        bundle_id="bundle-tool-policy-v2",
        policy_version="policy-tool-v2",
        base_model="Qwen/Qwen3-0.6B",
        adapter_artifact_id="adapter-tool-policy-v1",
        data_artifact_id="dataset-tool-policy-v1",
        reward_artifact_id="reward-evidence-gate-v1",
        config_fingerprint=stable_fingerprint({"loss": "dpo_kto_shadow", "gate": True, "revision": 2}),
        tokenizer_fingerprint="tokenizer-qwen3-v1",
        architecture="Qwen3ForCausalLM",
        task_type="finance-tool-policy",
        creator="exp015",
    )
    bundle_store.register(bundle_v2)
    manager.activate(bundle_v2, request=request, artifacts=registry, reason="smoke revision")
    rolled_back = manager.rollback()

    checker = CompatibilityChecker()
    base_mismatch = checker.check(
        bundle,
        CompatibilityRequest(base_model="Qwen/Qwen3-32B", tokenizer_fingerprint="tokenizer-qwen3-v1"),
        artifacts=registry,
    )
    tokenizer_mismatch = checker.check(
        bundle,
        CompatibilityRequest(base_model="Qwen/Qwen3-0.6B", tokenizer_fingerprint="tokenizer-other"),
        artifacts=registry,
    )
    analysis_only_rejected = False
    try:
        builder.build(
            bundle_id="bundle-weak-label",
            policy_version="policy-weak-label",
            base_model="Qwen/Qwen3-0.6B",
            adapter_artifact_id="adapter-tool-policy-v1",
            data_artifact_id="weak-label-analysis-v1",
            reward_artifact_id="reward-evidence-gate-v1",
            tokenizer_fingerprint="tokenizer-qwen3-v1",
            architecture="Qwen3ForCausalLM",
            task_type="finance-tool-policy",
        )
    except ValueError:
        analysis_only_rejected = True

    snapshot = {"artifacts": registry.list_records()}
    replay = replay_artifacts(snapshot, {row["artifact_id"]: row for row in registry.list_records()})
    REPLAY.parent.mkdir(parents=True, exist_ok=True)
    REPLAY.write_text(json.dumps(replay, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {
        "artifact_count": len(registered),
        "bundle_count": len(bundle_store.list()),
        "activation_success": activated.get("bundle_id") == bundle.bundle_id,
        "rollback_success": bool(rolled_back and rolled_back.get("bundle_id") == bundle.bundle_id),
        "compatibility_failure_count": int(not base_mismatch.compatible) + int(not tokenizer_mismatch.compatible),
        "base_model_mismatch_reasons": base_mismatch.reasons,
        "tokenizer_mismatch_reasons": tokenizer_mismatch.reasons,
        "analysis_only_rejected": analysis_only_rejected,
        "drift_count": replay["drift_count"],
        "replayable": replay["replayable"],
        "weight_uri_only": all(row.get("weight_uri_only", False) for row in registered if row.get("kind") == "adapter"),
        "real_model_call": False,
        "real_weight_load": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic registry smoke only",
            "Adapter registry stores URI and sha256 metadata, not model weights",
            "Weak-label dataset is analysis-only and cannot enter an active bundle",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
