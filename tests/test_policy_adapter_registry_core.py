from training.artifact_registry import ArtifactRegistry, RegistryArtifact
from training.policy_bundle import PolicyBundleBuilder, PolicyBundleStore


def _registry(tmp_path):
    registry = ArtifactRegistry(tmp_path / "artifacts")
    adapter = registry.register(RegistryArtifact(
        artifact_id="adapter:v1",
        kind="adapter",
        version="v1",
        uri="s3://weights/adapter-v1",
        sha256="a" * 64,
        size_bytes=100,
        base_model="Qwen/Qwen3-0.6B",
        architecture="qwen3",
        adapter_type="lora",
        tokenizer_fingerprint="tok-1",
        task_type="tool-selection",
        source="human_review",
        lineage=["base:qwen3-0.6b"],
    ))
    data = registry.register(RegistryArtifact(
        artifact_id="dataset:v1", kind="dataset", version="v1", uri="file://dataset.jsonl",
        sha256="b" * 64, source="human_review", lineage=["raw:review"], task_type="tool-selection",
    ))
    reward = registry.register(RegistryArtifact(
        artifact_id="reward:v1", kind="reward", version="v1", uri="file://reward.json",
        sha256="c" * 64, source="human_review", lineage=["config:gate"], task_type="tool-selection",
    ))
    return registry, adapter, data, reward


def test_artifact_fingerprint_is_stable_and_duplicate_registration_is_idempotent(tmp_path):
    registry, adapter, _, _ = _registry(tmp_path)
    repeated = registry.register(RegistryArtifact.from_dict(adapter))
    assert repeated["fingerprint"] == adapter["fingerprint"]
    assert len(registry.list_records()) == 3
    assert registry.manifest()["artifact_count"] == 3
    assert repeated["weight_uri_only"] is True


def test_analysis_only_artifact_is_inferred_from_weak_label_source(tmp_path):
    artifact = RegistryArtifact(
        artifact_id="dataset:weak", kind="dataset", version="weak", uri="file://weak.jsonl",
        sha256="d" * 64, source="weak_label", lineage=["raw:public"],
    )
    assert artifact.analysis_only is True


def test_policy_bundle_builder_checks_artifact_kinds_and_builds_store(tmp_path):
    registry, adapter, data, reward = _registry(tmp_path)
    bundle = PolicyBundleBuilder(registry).build(
        bundle_id="bundle:v1",
        policy_version="policy:v1",
        base_model="Qwen/Qwen3-0.6B",
        adapter_artifact_id=adapter["artifact_id"],
        data_artifact_id=data["artifact_id"],
        reward_artifact_id=reward["artifact_id"],
        tokenizer_fingerprint="tok-1",
        architecture="qwen3",
        task_type="tool-selection",
    )
    store = PolicyBundleStore(tmp_path / "bundles")
    assert store.register(bundle)["fingerprint"] == bundle.fingerprint
    assert store.register(bundle)["fingerprint"] == bundle.fingerprint
    assert len(store.list()) == 1


def test_policy_bundle_rejects_base_model_mismatch(tmp_path):
    registry, adapter, data, reward = _registry(tmp_path)
    try:
        PolicyBundleBuilder(registry).build(
            bundle_id="bundle:bad",
            policy_version="policy:bad",
            base_model="other/model",
            adapter_artifact_id=adapter["artifact_id"],
            data_artifact_id=data["artifact_id"],
            reward_artifact_id=reward["artifact_id"],
        )
    except ValueError as exc:
        assert "base_model" in str(exc)
    else:
        raise AssertionError("expected base model mismatch")
