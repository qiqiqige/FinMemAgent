from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RESULT = ROOT / "results" / "smoke-report.json"
REPLAY = ROOT / "results" / "replay.json"


def main() -> int:
    from backend.app.infra.data_retention import DataRetentionManager, DeletionRequest
    from backend.app.infra.postgres_lifecycle import (
        BackupManifest,
        MigrationPlanner,
        MigrationSpec,
        RestoreRequest,
        restore_backup,
        verify_backup,
    )

    migrations = [
        MigrationSpec("1.0", "create table sessions(id text primary key)", "drop table sessions"),
        MigrationSpec("1.1", "alter table sessions add column workspace_id text", dependencies=("1.0",)),
        MigrationSpec("2.0", "drop table legacy", destructive=True, dependencies=("1.1",)),
    ]
    planner = MigrationPlanner(migrations)
    valid_plan = planner.plan("0.0", "1.1")
    drift_plan = planner.plan("1.0", "1.1", applied_checksums={"1.0": "drifted"})
    destructive_plan = planner.plan("1.1", "2.0")

    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    manifest = BackupManifest(
        backup_id="backup-001",
        source_db="finmem-prod",
        schema_version="1.1",
        created_at=now.isoformat(),
        object_uri="s3://finmem-backups/backup-001.dump",
        sha256="a" * 64,
        size_bytes=4096,
        retention_until=(now + timedelta(days=30)).isoformat(),
        encryption_ref="kms://finmem/prod",
    )
    backup = verify_backup(manifest, now=now)
    restore_ok = restore_backup(manifest, RestoreRequest("backup-001", "finmem-restore", "1.1", dry_run=True), current_schema="1.1", now=now)
    restore_bad = restore_backup(manifest, RestoreRequest("backup-001", "finmem-restore", "2.0", dry_run=True), current_schema="1.1", now=now)

    manager = DataRetentionManager(default_retention_days=1)
    manager.register_resource("doc-a", "ws-a")
    manager.register_resource("doc-hold", "ws-a", legal_hold=True)
    manager.register_resource("doc-b", "ws-b")
    request = DeletionRequest("ws-a", "alice", ("doc-a", "doc-b"), reason="user deletion", retention_days=1)
    deletion = manager.request_delete(request, now=now)
    held = manager.request_delete(DeletionRequest("ws-a", "alice", ("doc-hold",), reason="user deletion"), now=now)
    purged = manager.purge_due("ws-a", resource_ids=["doc-a"], now=now + timedelta(days=1, seconds=1), confirm=True)
    replay = {
        "migration_plan": valid_plan.to_dict(),
        "backup": backup.to_dict(),
        "restore": restore_ok.to_dict(),
        "deletion": deletion.to_dict(),
        "purged": purged,
    }
    REPLAY.parent.mkdir(parents=True, exist_ok=True)
    REPLAY.write_text(json.dumps(replay, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {
        "migration_plan_valid_rate": 1.0 if valid_plan.valid else 0.0,
        "migration_order": [item.version for item in valid_plan.migrations],
        "checksum_drift_block_rate": 1.0 if any("checksum_drift" in item for item in drift_plan.blocked_reasons) else 0.0,
        "destructive_migration_blocked": any("destructive_migration" in item for item in destructive_plan.blocked_reasons),
        "backup_verify_rate": 1.0 if backup.verified else 0.0,
        "backup_redaction_pass": "finmem-prod" not in json.dumps(backup.to_dict()),
        "restore_preflight_block_rate": 1.0 if not restore_bad.preflight_pass else 0.0,
        "restore_dry_run": restore_ok.dry_run and not restore_ok.executed,
        "deletion_tombstone_rate": 1.0 if deletion.tombstoned_resources == ["doc-a"] else 0.0,
        "legal_hold_block_rate": 1.0 if held.blocked_legal_hold == ["doc-hold"] else 0.0,
        "cross_workspace_delete_leak_rate": 0.0 if deletion.blocked_workspace == ["doc-b"] else 1.0,
        "purge_after_retention": purged == ["doc-a"],
        "real_database_call": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic PostgreSQL lifecycle smoke with fake adapter",
            "No database credentials or live backup was used",
            "Deletion uses tombstone before purge and legal hold blocks removal",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
