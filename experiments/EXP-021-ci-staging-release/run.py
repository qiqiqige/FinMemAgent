"""Offline acceptance smoke for CI and staging release governance."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RESULT = ROOT / "results" / "smoke-report.json"


def _config(image_ref: str):
    from backend.app.release.staging_config import StagingConfig

    return StagingConfig(
        environment="staging",
        api_base_url="https://api.staging.example",
        model_endpoint="https://model.staging.example/v1",
        observability_endpoint="https://phoenix.staging.example/v1",
        secret_refs=("MODEL_API_KEY", "PHOENIX_API_KEY"),
        image_ref=image_ref,
    )


def main() -> int:
    from backend.app.release.release_contracts import DeployPlan, HealthReport, ReleaseManifest
    from backend.app.release.rollback import ReleasePointerManager, ReleasePointerError
    from scripts.release_preflight import validate_image_ref

    good_image = "registry.example/finmemagent:20270102"
    good_config = _config(good_image)
    good_manifest = ReleaseManifest("exp021-good", good_image, "v1", "cfg-exp021", {"api": "v1"}, True)
    valid_plan = DeployPlan("staging", good_manifest, good_config, (HealthReport("api", True, 200),))

    bad_config = _config("registry.example/finmemagent:latest")
    bad_manifest = ReleaseManifest("exp021-ci-fail", good_image, "v1", "cfg-exp021", {}, False)
    health_plan = DeployPlan("staging", good_manifest, good_config, (HealthReport("model", False, reason="timeout"),))

    with tempfile.TemporaryDirectory(prefix="exp021-release-") as directory:
        manager = ReleasePointerManager(directory)
        manager.activate({"release_id": "release-a", "image_ref": good_image}, dry_run=False)
        manager.activate({"release_id": "release-b", "image_ref": "registry.example/finmemagent:20270103"}, dry_run=False)
        before = manager.active()
        preview = manager.rollback(dry_run=True)
        after = manager.active()
        try:
            manager.activate({"release_id": "broken", "image_ref": good_image}, health_ok=False, dry_run=False)
            health_blocked = False
        except ReleasePointerError as error:
            health_blocked = str(error) == "health_gate_failed"

    redacted = json.dumps(good_config.to_dict(), ensure_ascii=False)
    report = {
        "ci_checks_pass_rate": 1.0 if valid_plan.preflight() == [] and "manifest_not_ready" in DeployPlan("staging", bad_manifest, good_config).preflight() else 0.0,
        "config_validation_rate": 1.0 if good_config.validate() == [] and "mutable_image_tag" in bad_config.validate() else 0.0,
        "immutable_image_rate": 1.0 if validate_image_ref(good_image)[0] and not validate_image_ref("registry.example/finmemagent:latest")[0] else 0.0,
        "health_gate_block_rate": 1.0 if "health_failed:model" in health_plan.preflight() and health_blocked else 0.0,
        "rollback_pointer_rate": 1.0 if preview["release_id"] == "release-a" and before == after else 0.0,
        "no_external_side_effect_rate": 1.0 if preview["dry_run"] and before == after else 0.0,
        "secret_redaction_rate": 1.0 if "MODEL_API_KEY" in redacted and "sk-" not in redacted else 0.0,
        "real_ci": False,
        "real_registry_push": False,
        "real_staging_deploy": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic release smoke only",
            "No registry push, staging endpoint, secret manager, or remote API was contacted",
            "Rollback assertion uses a local temporary pointer and append-only history",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
