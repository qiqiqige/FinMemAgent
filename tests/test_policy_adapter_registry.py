import json

from training.activation_manager import ActivationManager
from training.artifact_registry import ArtifactRegistry, RegistryArtifact
from training.policy_bundle import PolicyBundleBuilder, PolicyBundleStore
from training.registry_compatibility import CompatibilityChecker, CompatibilityRequest, replay_artifacts


def _registry(tmp_path):
    registry = ArtifactRegistry(tmp_path / "artifacts")
    adapter = RegistryArtifact(
        artifact_id="adapter-1", kind="adapter", version="v1", uri="s3://adapter-1", sha256="a" * 64,
        size_bytes=10, base_model="base", architecture="arch", tokenizer_fingerprint="tok", task_type="task", source="human_review",
    )
    data = RegistryArtifact(artifact_id="data-1", kind="dataset", version="v1", uri="registry://data", sha256="b" * 64, source="human_review")
    reward = RegistryArtifact(artifact_id="reward-1", kind="reward", version="v1", uri="registry://reward", sha256="c" * 64, source="human_review")
    for item in (adapter, data, reward):
        registry.register(item)
    return registry


def _bundle(registry, bundle_id="bundle-1"):
    return PolicyBundleBuilder(registry).build(
        bundle_id=bundle_id, policy_version=bundle_id, base_model="base", adapter_artifact_id="adapter-1",
        data_artifact_id="data-1", reward_artifact_id="reward-1", tokenizer_fingerprint="tok", architecture="arch", task_type="task",
    )


def test_adapter_is_uri_only_and_registration_is_idempotent(tmp_path):
    registry = _registry(tmp_path)
    row = registry.get("adapter-1")
    assert row["weight_uri_only"] is True
    assert "weights" not in json.dumps(row)
    again = registry.register(RegistryArtifact.from_dict(row))
    assert again["fingerprint"] == row["fingerprint"]
    assert len(registry.list_records()) == 3


def test_bundle_and_activation_rollback(tmp_path):
    registry = _registry(tmp_path)
    store = PolicyBundleStore(tmp_path / "bundles")
    first, second = _bundle(registry), _bundle(registry, "bundle-2")
    store.register(first)
    store.register(second)
    manager = ActivationManager(tmp_path / "activation")
    request = CompatibilityRequest(base_model="base", architecture="arch", tokenizer_fingerprint="tok", task_type="task")
    manager.activate(first, request=request, artifacts=registry)
    manager.activate(second, request=request, artifacts=registry)
    assert manager.rollback()["bundle_id"] == "bundle-1"


def test_compatibility_reports_mismatch_and_replay_drift(tmp_path):
    registry = _registry(tmp_path)
    bundle = _bundle(registry)
    report = CompatibilityChecker().check(bundle, CompatibilityRequest(base_model="other"), artifacts=registry)
    assert not report.compatible and "base_model_mismatch" in report.reasons
    rows = registry.list_records()
    snapshot = {"artifacts": rows}
    replay = replay_artifacts(snapshot, {row["artifact_id"]: {**row, "fingerprint": "drift"} for row in rows})
    assert replay["drift_count"] == 3


def test_analysis_only_source_cannot_enter_bundle(tmp_path):
    registry = _registry(tmp_path)
    weak = RegistryArtifact(artifact_id="weak", kind="dataset", version="weak", uri="registry://weak", sha256="d" * 64, source="weak_label")
    registry.register(weak)
    try:
        PolicyBundleBuilder(registry).build(bundle_id="bad", policy_version="bad", base_model="base", data_artifact_id="weak")
    except ValueError as exc:
        assert "analysis-only" in str(exc)
    else:
        raise AssertionError("analysis-only artifact was accepted")
