from datetime import datetime, timedelta, timezone

from backend.app.infra.data_retention import DataRetentionManager, DeletionRequest
from backend.app.infra.postgres_lifecycle import (
    BackupManifest,
    MigrationPlanner,
    MigrationSpec,
    RestoreRequest,
    restore_backup,
    verify_backup,
)


def _manifest():
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    return BackupManifest("b1", "prod", "1.1", now.isoformat(), "s3://b1", "a" * 64, 10, (now + timedelta(days=1)).isoformat(), "kms://key")


def test_migration_dependencies_and_checksum_drift_block():
    planner = MigrationPlanner([MigrationSpec("1.0", "a"), MigrationSpec("1.1", "b", dependencies=("1.0",))])
    plan = planner.plan("0.0", "1.1")
    assert plan.valid and [item.version for item in plan.migrations] == ["1.0", "1.1"]
    drift = planner.plan("1.0", "1.1", applied_checksums={"1.0": "wrong"})
    assert not drift.valid and "checksum_drift:1.0" in drift.blocked_reasons


def test_destructive_migration_is_blocked_without_flag():
    planner = MigrationPlanner([MigrationSpec("1.0", "a"), MigrationSpec("2.0", "drop", destructive=True)])
    assert not planner.plan("1.0", "2.0").valid
    assert planner.plan("1.0", "2.0", allow_destructive=True).valid


def test_backup_verification_redacts_source_and_requires_encryption():
    manifest = _manifest()
    result = verify_backup(manifest, now=datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert result.verified
    assert result.to_dict()["manifest"]["source_db"] == "[redacted]"
    missing = verify_backup(BackupManifest("b2", "prod", "1", "now", "s3://b2"))
    assert not missing.verified


def test_restore_schema_mismatch_blocks_and_dry_run_does_not_execute():
    manifest = _manifest()
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    good = restore_backup(manifest, RestoreRequest("b1", "restore", "1.1"), current_schema="1.1", now=now)
    bad = restore_backup(manifest, RestoreRequest("b1", "restore", "2.0"), current_schema="1.1", now=now)
    assert good.preflight_pass and good.dry_run and not good.executed
    assert not bad.preflight_pass and "schema_mismatch" in bad.reasons


def test_tombstone_legal_hold_and_cross_workspace_isolation():
    manager = DataRetentionManager(default_retention_days=1)
    manager.register_resource("a", "ws-a")
    manager.register_resource("hold", "ws-a", legal_hold=True)
    manager.register_resource("b", "ws-b")
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    result = manager.request_delete(DeletionRequest("ws-a", "alice", ("a", "b"), reason="delete", retention_days=1), now=now)
    assert result.tombstoned_resources == ["a"] and result.blocked_workspace == ["b"] and not result.allowed
    held = manager.request_delete(DeletionRequest("ws-a", "alice", ("hold",), reason="delete"), now=now)
    assert held.blocked_legal_hold == ["hold"]
    assert manager.purge_due("ws-a", resource_ids=["a"], now=now + timedelta(days=1, seconds=1), confirm=True) == ["a"]
