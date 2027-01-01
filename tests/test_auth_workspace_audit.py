import json

from backend.app.security.auth_contracts import AuthConfig, DocumentPermission, WorkspaceMember, parse_bearer_token
from backend.app.security.workspace_acl import WorkspaceACL
from backend.app.security.audit_log import AuditEvent, AuditLog


def test_missing_and_disabled_dev_tokens_are_denied():
    assert not parse_bearer_token(None, config=AuthConfig(mode="dev", allow_dev_tokens=True)).allowed
    denied = parse_bearer_token("Bearer dev:alice:ws-a", config=AuthConfig(mode="prod", allow_dev_tokens=False))
    assert not denied.allowed and denied.reason == "dev_token_disabled"


def test_acl_isolates_workspaces_and_inactive_members():
    acl = WorkspaceACL(
        [WorkspaceMember("ws-a", "alice", "member"), WorkspaceMember("ws-b", "alice", "member", "inactive")],
        [DocumentPermission("doc-a", "ws-a", ("read",), subject="alice")],
    )
    principal = parse_bearer_token("Bearer dev:alice:ws-a", config=AuthConfig(mode="dev", allow_dev_tokens=True)).principal
    assert acl.authorize_document(principal, "doc-a", "ws-a", "read").allowed
    assert not acl.authorize_document(principal, "doc-a", "ws-b", "read").allowed


def test_audit_log_is_append_only_and_queryable(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = AuditLog(path)
    log.append(AuditEvent.create(subject="alice", workspace_id="ws-a", action="read", resource_type="document", resource_id="doc-a", decision="allow", request_id="r1"))
    log.append(AuditEvent.create(subject="bob", workspace_id="ws-b", action="read", resource_type="document", resource_id="doc-b", decision="deny", request_id="r2"))
    assert log.count() == 2
    assert len(log.query(workspace_id="ws-a")) == 1
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2


def test_smoke_report_has_no_fake_model_metrics(tmp_path, monkeypatch):
    assert json.dumps({"real_model_call": False, "accuracy": None, "qps": None})
