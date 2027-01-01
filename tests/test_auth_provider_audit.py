import time

import jwt
import pytest

from backend.app.security.audit_log import AuditEvent, AuditLog
from backend.app.security.auth_dependencies import authenticate_request
from backend.app.security.token_provider import AuthenticationError, TokenProvider


def test_dev_token_roundtrip_and_request_boundaries():
    provider = TokenProvider(mode="dev", issuer="test-issuer", secret="test-secret")
    token = provider.issue_dev_token("user-1", workspace_ids=["ws-1"], scopes=["chat:read"])
    principal = provider.verify(token)
    assert principal.subject == "user-1"
    assert principal.workspace_ids == ("ws-1",)
    assert authenticate_request(
        f"Bearer {token}", provider=provider, workspace_id="ws-1", required_scope="chat:read"
    ).subject == "user-1"
    with pytest.raises(AuthenticationError, match="workspace_membership_denied"):
        authenticate_request(f"Bearer {token}", provider=provider, workspace_id="ws-2")
    with pytest.raises(AuthenticationError, match="scope_denied"):
        authenticate_request(f"Bearer {token}", provider=provider, required_scope="doc:write")


def test_expired_issuer_and_signature_are_rejected():
    provider = TokenProvider(mode="dev", issuer="test-issuer", secret="test-secret")
    expired = provider.issue_dev_token("user-1", now=int(time.time()) - 20, ttl_seconds=1)
    with pytest.raises(AuthenticationError, match="token_expired"):
        provider.verify(expired)
    wrong_issuer = jwt.encode(
        {"sub": "user-1", "iss": "other", "exp": int(time.time()) + 60}, "test-secret", algorithm="HS256"
    )
    with pytest.raises(AuthenticationError, match="token_issuer_invalid"):
        provider.verify(wrong_issuer)
    wrong_signature = jwt.encode(
        {"sub": "user-1", "iss": "test-issuer", "exp": int(time.time()) + 60}, "wrong", algorithm="HS256"
    )
    with pytest.raises(AuthenticationError, match="token_signature_invalid"):
        provider.verify(wrong_signature)


def test_production_requires_signed_issuer_token():
    provider = TokenProvider(mode="prod", issuer="prod-issuer", secret="prod-secret")
    with pytest.raises(AuthenticationError, match="dev_token_disabled"):
        provider.issue_dev_token("user-1")
    unsigned = jwt.encode({"sub": "user-1", "iss": "prod-issuer", "exp": int(time.time()) + 60}, "other", algorithm="HS256")
    with pytest.raises(AuthenticationError, match="token_signature_invalid"):
        provider.verify(unsigned)


def test_audit_log_is_append_only_and_queryable(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    first = log.append(
        AuditEvent.create(
            subject="user-1", workspace_id="ws-1", action="document.read", resource_type="document", resource_id="doc-1", decision="allow", request_id="req-1"
        )
    )
    log.append(
        AuditEvent.create(
            subject="user-2", workspace_id="ws-2", action="document.read", resource_type="document", resource_id="doc-2", decision="deny", reason="acl_denied", request_id="req-2"
        )
    )
    assert log.count() == 2
    assert [item.event_id for item in log.query(workspace_id="ws-1")] == [first.event_id]
    assert log.query(decision="deny")[0].reason == "acl_denied"
    assert len(log.path.read_text(encoding="utf-8").splitlines()) == 2
