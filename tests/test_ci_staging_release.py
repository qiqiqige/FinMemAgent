import json

import pytest

from backend.app.release.release_contracts import DeployPlan, HealthReport, ReleaseManifest
from backend.app.release.rollback import ReleasePointerError, ReleasePointerManager
from backend.app.release.staging_config import StagingConfig
from scripts.release_preflight import validate_image_ref


def _config(image_ref="registry.example/finmemagent:20270102"):
    return StagingConfig(
        environment="staging",
        api_base_url="https://api.example",
        model_endpoint="https://model.example/v1",
        observability_endpoint="https://otel.example/v1",
        secret_refs=("MODEL_API_KEY",),
        image_ref=image_ref,
    )


def _manifest(image_ref="registry.example/finmemagent:20270102", ci=True):
    return ReleaseManifest("sha-exp021", image_ref, "v1", "cfg", {"api": "v1"}, ci)


def test_release_manifest_requires_ci_and_immutable_image():
    assert _manifest().ready
    assert not _manifest(ci=False).ready
    assert not _manifest("registry.example/finmemagent:latest").ready


def test_staging_config_rejects_missing_secret_and_latest():
    missing = StagingConfig(api_base_url="https://api", model_endpoint="https://model", image_ref="x:v1")
    assert "secret_refs_missing" in missing.validate()
    assert "mutable_image_tag" in _config("registry.example/finmemagent:latest").validate()


def test_deploy_plan_health_gate_blocks_activation():
    plan = DeployPlan("staging", _manifest(), _config(), (HealthReport("model", False, reason="timeout"),))
    assert "health_failed:model" in plan.preflight()


def test_release_pointer_dry_run_is_side_effect_free(tmp_path):
    manager = ReleasePointerManager(tmp_path)
    manager.activate({"release_id": "a", "image_ref": "registry.example/finmemagent:v1"}, dry_run=False)
    manager.activate({"release_id": "b", "image_ref": "registry.example/finmemagent:v2"}, dry_run=False)
    before = json.dumps(manager.active(), sort_keys=True)
    preview = manager.rollback(dry_run=True)
    assert preview["release_id"] == "a"
    assert json.dumps(manager.active(), sort_keys=True) == before


def test_release_pointer_rejects_health_failure_and_preflight_image(tmp_path):
    manager = ReleasePointerManager(tmp_path)
    with pytest.raises(ReleasePointerError, match="health_gate_failed"):
        manager.activate({"release_id": "a", "image_ref": "registry.example/finmemagent:v1"}, health_ok=False, dry_run=False)
    assert validate_image_ref("registry.example/finmemagent@sha256:" + "a" * 64)[0]
    assert not validate_image_ref("registry.example/finmemagent:latest")[0]
