from datetime import datetime, timedelta, timezone

import pytest

from backend.app.infra.data_retention import DataRetentionManager, DeletionRequest


def test_tombstone_is_idempotent_and_audited():
    manager = DataRetentionManager(default_retention_days=1)
    manager.register_resource("doc-1", "ws-a")
    request = DeletionRequest("ws-a", "alice", ("doc-1",), reason="user deletion", retention_days=1)
    first = manager.request_delete(request, now=datetime(2027, 1, 1, tzinfo=timezone.utc))
    second = manager.request_delete(request, now=datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert first.allowed and first.tombstoned_resources == ["doc-1"]
    assert second.already_tombstoned == ["doc-1"]
    assert len(manager.audit_events(workspace_id="ws-a")) == 2


def test_workspace_mismatch_cannot_delete():
    manager = DataRetentionManager()
    manager.register_resource("doc-1", "ws-a")
    result = manager.request_delete(DeletionRequest("ws-b", "alice", ("doc-1",), reason="delete"))
    assert not result.allowed
    assert result.blocked_workspace == ["doc-1"]
    assert manager.resource("doc-1").tombstoned_at is None


def test_legal_hold_blocks_tombstone_and_purge_after_retention():
    manager = DataRetentionManager(default_retention_days=1)
    manager.register_resource("doc-hold", "ws-a", legal_hold=True)
    blocked = manager.request_delete(DeletionRequest("ws-a", "legal", ("doc-hold",), reason="delete"))
    assert blocked.blocked_legal_hold == ["doc-hold"]
    manager.register_resource("doc-2", "ws-a")
    start = datetime(2027, 1, 1, tzinfo=timezone.utc)
    tombstone = manager.request_delete(DeletionRequest("ws-a", "alice", ("doc-2",), reason="delete", retention_days=1), now=start)
    assert tombstone.tombstoned_resources == ["doc-2"]
    assert manager.purge_due("ws-a", resource_ids=["doc-2"], now=start + timedelta(hours=23), confirm=True) == []
    assert manager.purge_due("ws-a", resource_ids=["doc-2"], now=start + timedelta(days=1, seconds=1), confirm=True) == ["doc-2"]


def test_purge_requires_explicit_confirmation():
    manager = DataRetentionManager(default_retention_days=0)
    manager.register_resource("doc-1", "ws-a")
    manager.request_delete(DeletionRequest("ws-a", "alice", ("doc-1",), reason="delete", retention_days=0), now=datetime.now(timezone.utc))
    assert manager.purge_due("ws-a", resource_ids=["doc-1"], now=datetime.now(timezone.utc), confirm=False) == []

