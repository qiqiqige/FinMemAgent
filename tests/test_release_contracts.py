from backend.app.release.release_contracts import DeployPlan, HealthGate, HealthReport, ReleaseManifest, RollbackManager
from backend.app.release.staging_config import StagingConfig


def _manifest(image="registry.example/finmem:20270101"):
    return ReleaseManifest("abc123", image, "v1", "cfg-hash", {"policy": "v1"}, ci_checks_passed=True)


def _config(image="registry.example/finmem:20270101"):
    return StagingConfig("staging", "https://api.example", "https://model.example", "https://otel.example", 10, ("OPENAI_API_KEY",), image)


def test_staging_config_rejects_latest_and_redacts_secret():
    bad = _config("registry.example/finmem:latest")
    assert "mutable_image_tag" in bad.validate()
    assert "OPENAI_API_KEY" in bad.to_dict()["secret_refs"]
    assert "sk-secret" not in StagingConfig.from_mapping({**bad.to_dict(), "metadata": {"api_key": "sk-secret"}}).to_dict().__str__()


def test_manifest_requires_ci_and_immutable_image():
    assert _manifest().ready
    assert not ReleaseManifest("abc", "registry/finmem:latest", "v1", "cfg", ci_checks_passed=True).ready
    assert not ReleaseManifest("abc", "registry/finmem@sha256:abc", "v1", "cfg", ci_checks_passed=False).ready


def test_deploy_plan_blocks_health_and_invalid_config():
    plan = DeployPlan("staging", _manifest(), _config(), (HealthReport("model", False, reason="timeout"),))
    reasons = plan.preflight()
    assert "health_failed:model" in reasons
    assert HealthGate().check([HealthReport("model", False)])[0] is False


def test_rollback_pointer_supports_dry_run_and_history(tmp_path):
    manager = RollbackManager(tmp_path / "active.json")
    first, second = _manifest(), _manifest("registry.example/finmem:20270102")
    manager.activate(first, dry_run=False)
    manager.activate(second, dry_run=False)
    preview = manager.rollback(dry_run=True)
    assert preview.changed and preview.dry_run
    manager.rollback(dry_run=False)
    assert manager.active()["fingerprint"] == first.fingerprint
