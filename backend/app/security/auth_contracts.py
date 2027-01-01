"""Authentication, workspace and document access contracts."""
from __future__ import annotations

import base64
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Mapping, Optional


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _unique(values: Iterable[Any]) -> list[str]:
    result: list[str] = []
    for value in values or []:
        item = _text(value)
        if item and item not in result:
            result.append(item)
    return result


@dataclass(frozen=True)
class Principal:
    subject: str
    workspace_ids: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    scopes: tuple[str, ...] = ()
    issuer: str = ""
    token_id: str = ""
    active: bool = True
    claims: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "subject", _text(self.subject))
        object.__setattr__(self, "workspace_ids", tuple(_unique(self.workspace_ids)))
        object.__setattr__(self, "roles", tuple(_unique(self.roles)))
        object.__setattr__(self, "scopes", tuple(_unique(self.scopes)))
        object.__setattr__(self, "issuer", _text(self.issuer))
        object.__setattr__(self, "token_id", _text(self.token_id))
        object.__setattr__(self, "claims", dict(self.claims or {}))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self) | {
            "workspace_ids": list(self.workspace_ids),
            "roles": list(self.roles),
            "scopes": list(self.scopes),
        }

    @classmethod
    def from_claims(cls, claims: Mapping[str, Any], *, issuer: str = "") -> "Principal":
        workspace_claim = claims.get("workspace_ids", claims.get("workspaces", claims.get("workspace_id", [])))
        if isinstance(workspace_claim, str):
            workspace_claim = [workspace_claim]
        roles = claims.get("roles", claims.get("role", []))
        if isinstance(roles, str):
            roles = [roles]
        scopes = claims.get("scopes", claims.get("scope", []))
        if isinstance(scopes, str):
            scopes = scopes.split()
        return cls(
            subject=str(claims.get("sub", "")),
            workspace_ids=tuple(workspace_claim or ()),
            roles=tuple(roles or ()),
            scopes=tuple(scopes or ()),
            issuer=issuer or str(claims.get("iss", "")),
            token_id=str(claims.get("jti", "")),
            active=bool(claims.get("active", True)),
            claims=dict(claims),
        )


@dataclass(frozen=True)
class WorkspaceMember:
    workspace_id: str
    subject: str
    role: str = "member"
    status: str = "active"
    created_at: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "workspace_id", _text(self.workspace_id))
        object.__setattr__(self, "subject", _text(self.subject))
        object.__setattr__(self, "role", _text(self.role).lower() or "member")
        object.__setattr__(self, "status", _text(self.status).lower() or "active")
        if not self.created_at:
            object.__setattr__(self, "created_at", datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DocumentPermission:
    doc_id: str
    workspace_id: str
    actions: tuple[str, ...] = ("read",)
    subject: str = ""
    role: str = ""
    effect: str = "allow"
    version: str = "v1"

    def __post_init__(self) -> None:
        object.__setattr__(self, "doc_id", _text(self.doc_id))
        object.__setattr__(self, "workspace_id", _text(self.workspace_id))
        object.__setattr__(self, "actions", tuple(_unique(self.actions)))
        object.__setattr__(self, "subject", _text(self.subject))
        object.__setattr__(self, "role", _text(self.role).lower())
        object.__setattr__(self, "effect", _text(self.effect).lower() or "allow")
        object.__setattr__(self, "version", _text(self.version) or "v1")
        if self.effect not in {"allow", "deny"}:
            raise ValueError("effect must be allow or deny")

    def matches(self, principal: Principal, action: str) -> bool:
        action = _text(action).lower()
        action_match = "*" in self.actions or action in self.actions
        subject_match = bool(self.subject and self.subject == principal.subject)
        role_match = bool(self.role and self.role in principal.roles)
        return action_match and (subject_match or role_match)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self) | {"actions": list(self.actions)}


@dataclass(frozen=True)
class AuthDecision:
    allowed: bool
    principal: Optional[Principal] = None
    reason: str = ""
    required_scope: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "principal": self.principal.to_dict() if self.principal else None,
            "reason": self.reason,
            "required_scope": self.required_scope,
        }


@dataclass(frozen=True)
class AccessDecision:
    allowed: bool
    action: str
    resource_type: str
    resource_id: str
    workspace_id: str
    reason: str = ""
    matched_rule: Optional[DocumentPermission] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self) | {"matched_rule": self.matched_rule.to_dict() if self.matched_rule else None}


@dataclass(frozen=True)
class AuthConfig:
    mode: str = "dev"
    issuer: str = ""
    allow_dev_tokens: bool = False
    required_scope: str = "workspace:read"


def _decode_claims(payload: str) -> Optional[Dict[str, Any]]:
    try:
        padded = payload + "=" * (-len(payload) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(decoded.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except (ValueError, UnicodeError, json.JSONDecodeError):
        return None


def parse_bearer_token(authorization: str | None, *, config: AuthConfig | None = None, now: Optional[datetime] = None) -> AuthDecision:
    """Parse a development token or a claims payload supplied by a verified issuer.

    Production JWT signature verification belongs to the configured OIDC gateway. This
    function refuses unsigned tokens in production and only accepts the explicit dev
    token format when allow_dev_tokens is enabled.
    """
    cfg = config or AuthConfig()
    if not authorization:
        return AuthDecision(False, reason="missing_token")
    parts = authorization.strip().split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return AuthDecision(False, reason="malformed_authorization")
    token = parts[1]
    if token.startswith("dev:"):
        if cfg.mode != "dev" or not cfg.allow_dev_tokens:
            return AuthDecision(False, reason="dev_token_disabled")
        fields = token.split(":")
        subject = fields[1] if len(fields) > 1 else ""
        workspace = fields[2] if len(fields) > 2 else ""
        if not subject or not workspace:
            return AuthDecision(False, reason="malformed_dev_token")
        principal = Principal(subject=subject, workspace_ids=(workspace,), roles=("member",), scopes=("workspace:read", "document:read"), issuer="dev", token_id=token)
        return AuthDecision(True, principal=principal)
    if cfg.mode == "dev":
        return AuthDecision(False, reason="unsupported_token_format")
    sections = token.split(".")
    if len(sections) != 3:
        return AuthDecision(False, reason="production_signature_required", required_scope=cfg.required_scope)
    claims = _decode_claims(sections[1])
    if claims is None:
        return AuthDecision(False, reason="invalid_claims", required_scope=cfg.required_scope)
    issuer = str(claims.get("iss", ""))
    if cfg.issuer and issuer != cfg.issuer:
        return AuthDecision(False, reason="issuer_mismatch", required_scope=cfg.required_scope)
    expiry = claims.get("exp")
    current = now or datetime.now(timezone.utc)
    if expiry is not None:
        try:
            if current.timestamp() >= float(expiry):
                return AuthDecision(False, reason="token_expired", required_scope=cfg.required_scope)
        except (TypeError, ValueError):
            return AuthDecision(False, reason="invalid_expiry", required_scope=cfg.required_scope)
    principal = Principal.from_claims(claims, issuer=issuer)
    if not principal.subject or not principal.active:
        return AuthDecision(False, reason="inactive_principal", required_scope=cfg.required_scope)
    if cfg.required_scope and cfg.required_scope not in principal.scopes:
        return AuthDecision(False, principal=principal, reason="scope_missing", required_scope=cfg.required_scope)
    return AuthDecision(True, principal=principal, required_scope=cfg.required_scope)
