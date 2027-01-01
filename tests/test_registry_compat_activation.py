from training.activation_manager import ActivationManager
from training.artifact_registry import ArtifactRegistry, RegistryArtifact
from training.registry_compatibility import CompatibilityChecker, CompatibilityRequest, replay_artifacts


def _artifacts(tmp_path):
    registry = ArtifactRegistry(tmp_path / "artifacts")
    adapter = registry.register(
        RegistryArtifact(
            artifact_id="adapter-v1",
            kind="adapter",
            version="adapter-v1",
            uri="s3://weights/adapter-v1",
            sha256="abc123",
            size_bytes=10,
            base_model="Qwen/Qwen3-0.6B",
            architecture="qwen3",
            tokenizer_fingerprint="tok-v1",
            task_type="tool-policy",
        )
    )
    reward = registry.register(
        RegistryArtifact(
            artifact_id="reward-v1",
            kind="reward",
            version="evidence-gate-v1",
            source="human_review",
        )
    )
    return registry, {adapter["artifact_id"]: adapter, reward["artifact_id"]: reward}


def _bundle():
    return {
        "bundle_id": "bundle-v1",
        "policy_version": "policy-v1",
        "base_model": "Qwen/Qwen3-0.6B",
        "adapter_artifact_id": "adapter-v1",
        "reward_artifact_id": "reward-v1",
        "architecture": "qwen3",
        "tokenizer_fingerprint": "tok-v1",
        "task_type": "tool-policy",
    }


def test_compatibility_uses_registered_adapter_and_reward(tmp_path):
    registry, artifacts = _artifacts(tmp_path)
    report = CompatibilityChecker().check(
        _bundle(),
        CompatibilityRequest(
            base_model="Qwen/Qwen3-0.6B",
            architecture="qwen3",
            tokenizer_fingerprint="tok-v1",
            task_type="tool-policy",
            evidence_reward_version="evidence-gate-v1",
        ),
        artifacts=registry,
    )
    assert report.compatible
    assert not report.reasons


def test_compatibility_reports_model_mismatch(tmp_path):
    _, artifacts = _artifacts(tmp_path)
    report = CompatibilityChecker().check(
        _bundle(),
        {"base_model": "Qwen/Qwen3-1.7B", "tokenizer_fingerprint": "tok-v1"},
        artifacts=artifacts,
    )
    assert not report.compatible
    assert "base_model_mismatch" in report.reasons


def test_activation_rollback_and_replay(tmp_path):
    manager = ActivationManager(tmp_path / "activation", enabled=True)
    first = manager.activate({**_bundle(), "bundle_id": "bundle-v1"})
    second = manager.activate({**_bundle(), "bundle_id": "bundle-v2"})
    assert second["previous_bundle_id"] == "bundle-v1"
    rolled = manager.rollback()
    assert rolled["bundle_id"] == "bundle-v1"
    artifact = {"artifact_id": "a1", "fingerprint": "fp1"}
    assert manager.replay({"artifacts": [artifact]}, {"a1": artifact})["replayable"]
    assert manager.replay({"artifacts": [artifact]}, {"a1": {"fingerprint": "fp2"}})["drift_count"] == 1


def test_disabled_activation_does_not_write_pointer(tmp_path):
    manager = ActivationManager(tmp_path / "activation", enabled=False)
    try:
        manager.activate(_bundle())
    except RuntimeError as exc:
        assert "disabled" in str(exc)
    else:
        raise AssertionError("disabled activation must fail")
    assert manager.active() is None


def test_replay_reports_missing_artifacts():
    result = replay_artifacts({"artifacts": [{"artifact_id": "missing", "fingerprint": "fp"}]}, {})
    assert result["replayable"] is False
    assert result["missing_ids"] == ["missing"]
