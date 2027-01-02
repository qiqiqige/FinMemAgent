import json

import pytest

from backend.app.release.rollback import ReleasePointerError, ReleasePointerManager
from scripts.release_preflight import validate_image_ref


def _manifest(release_id: str, image_ref: str = "registry.example/finmem:v1"):
    return {"release_id": release_id, "git_sha": release_id, "image_ref": image_ref, "schema_version": "1"}


def test_activation_history_and_dry_run_no_side_effect(tmp_path):
    manager = ReleasePointerManager(tmp_path)
    preview = manager.activate(_manifest("a"), dry_run=True)
    assert preview["dry_run"] is True
    assert manager.active() is None
    manager.activate(_manifest("a"), dry_run=False)
    manager.activate(_manifest("b", "registry.example/finmem@sha256:" + "a" * 64), dry_run=False)
    assert manager.active()["release_id"] == "b"
    assert len(manager.history()) == 2


def test_rollback_previous_and_dry_run(tmp_path):
    manager = ReleasePointerManager(tmp_path)
    manager.activate(_manifest("a"), dry_run=False)
    manager.activate(_manifest("b"), dry_run=False)
    preview = manager.rollback(dry_run=True)
    assert preview["release_id"] == "a"
    assert manager.active()["release_id"] == "b"
    result = manager.rollback(dry_run=False)
    assert result["release_id"] == "a"
    assert manager.active()["release_id"] == "a"


def test_health_gate_and_unknown_target_fail(tmp_path):
    manager = ReleasePointerManager(tmp_path)
    with pytest.raises(ReleasePointerError, match="health_gate_failed"):
        manager.activate(_manifest("a"), health_ok=False, dry_run=False)
    with pytest.raises(ReleasePointerError, match="rollback_target_unknown"):
        manager.rollback("missing", dry_run=True)


def test_image_ref_preflight_rejects_latest_and_accepts_digest():
    assert validate_image_ref("registry.example/finmem:latest")[0] is False
    assert validate_image_ref("registry.example/finmem@sha256:" + "a" * 64)[0] is True
