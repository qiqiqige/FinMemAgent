from datetime import datetime, timedelta, timezone

from backend.app.security import (
    AuthConfig,
    DocumentPermission,
    Principal,
    WorkspaceACL,
    WorkspaceMember,
    parse_bearer_token,
)


def test_dev_bearer_requires_explicit_dev_mode():
    denied = parse_bearer_token("Bearer dev:alice:ws-1", config=AuthConfig(mode="dev", allow_dev_tokens=False))
    assert not denied.allowed
    assert denied.reason == "dev_token_disabled"
    allowed = parse_bearer_token("Bearer dev:alice:ws-1", config=AuthConfig(mode="dev", allow_dev_tokens=True))
    assert allowed.allowed
    assert allowed.principal.subject == "alice"
    assert "ws-1" in allowed.principal.workspace_ids


def test_production_jwt_requires_issuer_scope_and_expiry():
    import base64, json
    def enc(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
    now = datetime.now(timezone.utc)
    token = ".".join([enc({"alg": "RS256"}), enc({"sub": "alice", "iss": "issuer", "workspace_ids": ["ws-1"], "scopes": ["workspace:read"], "exp": (now + timedelta(minutes=5)).timestamp()}), "signature"])
    decision = parse_bearer_token("Bearer " + token, config=AuthConfig(mode="prod", issuer="issuer"), now=now)
    assert decision.allowed
    expired = parse_bearer_token("Bearer " + token, config=AuthConfig(mode="prod", issuer="issuer"), now=now + timedelta(minutes=6))
    assert not expired.allowed and expired.reason == "token_expired"


def test_workspace_acl_denies_cross_workspace_and_inactive_member():
    principal = Principal("alice", workspace_ids=("ws-1",), roles=("member",))
    acl = WorkspaceACL([WorkspaceMember("ws-1", "alice", "member"), WorkspaceMember("ws-2", "alice", "member", "inactive")])
    assert acl.authorize_workspace(principal, "ws-1").allowed
    assert not acl.authorize_workspace(principal, "ws-2").allowed
    assert acl.authorize_workspace(principal, "ws-2").reason == "workspace_not_in_token"


def test_document_acl_is_deny_by_default_and_supports_explicit_rule():
    principal = Principal("alice", workspace_ids=("ws-1",), roles=("member",))
    acl = WorkspaceACL([WorkspaceMember("ws-1", "alice")])
    denied = acl.authorize_document(principal, "doc-1", "ws-1", "read")
    assert not denied.allowed and denied.reason == "acl_missing"
    acl.add_permission(DocumentPermission("doc-1", "ws-1", ("read",), subject="alice"))
    assert acl.authorize_document(principal, "doc-1", "ws-1", "read").allowed
    acl.add_permission(DocumentPermission("doc-1", "ws-1", ("read",), subject="alice", effect="deny"))
    assert not acl.authorize_document(principal, "doc-1", "ws-1", "read").allowed


def test_workspace_admin_can_access_document_without_explicit_acl():
    principal = Principal("admin", workspace_ids=("ws-1",), roles=("admin",))
    acl = WorkspaceACL([WorkspaceMember("ws-1", "admin", "admin")])
    assert acl.authorize_document(principal, "doc-1", "ws-1", "read").allowed
    assert acl.authorize_document(principal, "doc-1", "ws-1", "write").allowed


def test_document_acl_can_match_workspace_member_role():
    principal = Principal("member-1", workspace_ids=("ws-1",), roles=())
    acl = WorkspaceACL([WorkspaceMember("ws-1", "member-1", "analyst")])
    acl.add_permission(DocumentPermission("doc-1", "ws-1", ("read",), role="analyst"))
    assert acl.authorize_document(principal, "doc-1", "ws-1", "read").allowed
