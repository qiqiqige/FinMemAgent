"""Signed token provider for local and OIDC-compatible authentication boundaries."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from typing import Any, Iterable, Mapping, Optional

try:
    from .auth_contracts import Principal
except ImportError:  # pragma: no cover
    from dataclasses import dataclass, field

    @dataclass(frozen=True)
    class Principal:  # type: ignore[no-redef]
        subject: str
        workspace_ids: tuple[str, ...] = ()
        roles: tuple[str, ...] = ()
        scopes: tuple[str, ...] = ()
        issuer: str = ""
        token_id: str = ""
        claims: Mapping[str, Any] = field(default_factory=dict)

        @classmethod
        def from_claims(cls, claims: Mapping[str, Any], **_: Any) -> "Principal":
            raw_scopes = claims.get("scope", claims.get("scopes", ()))
            if isinstance(raw_scopes, str):
                raw_scopes = raw_scopes.split()
            return cls(
                subject=str(claims.get("sub", "")),
                workspace_ids=tuple(claims.get("workspace_ids", ()) or ()),
                roles=tuple(claims.get("roles", ()) or ()),
                scopes=tuple(raw_scopes or ()),
                issuer=str(claims.get("iss", "")),
                token_id=str(claims.get("jti", "")),
                claims=dict(claims),
            )


class AuthenticationError(ValueError):
    """Raised when a bearer token cannot be trusted."""


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _encode_hs256(payload: Mapping[str, Any], secret: str) -> str:
    header = _b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64encode(json.dumps(dict(payload), separators=(",", ":"), sort_keys=True).encode())
    signing_input = f"{header}.{body}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{body}.{_b64encode(signature)}"


def _decode_hs256(token: str, secret: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthenticationError("token_invalid")
    try:
        header = json.loads(_b64decode(parts[0]).decode("utf-8"))
        payload = json.loads(_b64decode(parts[1]).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AuthenticationError("token_invalid") from exc
    if header.get("alg") != "HS256":
        raise AuthenticationError("token_algorithm_invalid")
    expected = hmac.new(secret.encode("utf-8"), f"{parts[0]}.{parts[1]}".encode("ascii"), hashlib.sha256).digest()
    try:
        provided = _b64decode(parts[2])
    except Exception as exc:
        raise AuthenticationError("token_signature_invalid") from exc
    if not hmac.compare_digest(expected, provided):
        raise AuthenticationError("token_signature_invalid")
    return payload


class TokenProvider:
    """JWT provider with an explicit dev mode and issuer/signature checks."""

    def __init__(
        self,
        *,
        mode: Optional[str] = None,
        issuer: Optional[str] = None,
        secret: Optional[str] = None,
        algorithm: str = "HS256",
        audience: Optional[str] = None,
        leeway_seconds: int = 0,
    ) -> None:
        self.mode = str(mode or os.getenv("AUTH_MODE", "dev")).strip().lower()
        self.issuer = str(issuer or os.getenv("AUTH_ISSUER", "finmem-local")).strip()
        self.secret = str(secret or os.getenv("AUTH_JWT_SECRET", "")).strip()
        self.algorithm = algorithm
        self.audience = str(audience or os.getenv("AUTH_AUDIENCE", "")).strip() or None
        self.leeway_seconds = max(0, int(leeway_seconds))
        if self.mode not in {"dev", "oidc", "production", "prod"}:
            raise ValueError("unsupported_auth_mode")

    @property
    def production(self) -> bool:
        return self.mode in {"oidc", "production", "prod"}

    def issue_dev_token(
        self,
        subject: str,
        *,
        workspace_ids: Iterable[str] = (),
        roles: Iterable[str] = ("member",),
        scopes: Iterable[str] = ("chat:read",),
        ttl_seconds: int = 3600,
        now: Optional[int] = None,
    ) -> str:
        if self.mode != "dev":
            raise AuthenticationError("dev_token_disabled")
        if not self.secret:
            raise AuthenticationError("dev_secret_missing")
        issued = int(now if now is not None else time.time())
        payload = {
            "sub": str(subject),
            "workspace_ids": list(workspace_ids),
            "roles": list(roles),
            "scope": list(scopes),
            "iss": self.issuer,
            "jti": uuid.uuid4().hex,
            "iat": issued,
            "exp": issued + max(1, int(ttl_seconds)),
        }
        if self.audience:
            payload["aud"] = self.audience
        if self.algorithm != "HS256":
            raise AuthenticationError("token_algorithm_unsupported")
        return _encode_hs256(payload, self.secret)

    def verify(self, token: str, *, now: Optional[int] = None) -> Principal:
        raw = str(token or "").strip()
        if not raw:
            raise AuthenticationError("bearer_token_missing")
        if not self.secret:
            raise AuthenticationError("token_verification_key_missing")
        if self.algorithm != "HS256":
            raise AuthenticationError("token_algorithm_unsupported")
        claims = _decode_hs256(raw, self.secret)
        subject = str(claims.get("sub", "") or "").strip()
        if not subject:
            raise AuthenticationError("token_subject_missing")
        if str(claims.get("iss", "")) != self.issuer:
            raise AuthenticationError("token_issuer_invalid")
        expires = claims.get("exp")
        if expires is None:
            raise AuthenticationError("token_expiry_missing")
        try:
            current_time = int(now if now is not None else time.time())
            expiry_time = int(expires)
        except (TypeError, ValueError) as exc:
            raise AuthenticationError("token_expiry_invalid") from exc
        if current_time > expiry_time + self.leeway_seconds:
            raise AuthenticationError("token_expired")
        if self.audience and claims.get("aud") != self.audience:
            raise AuthenticationError("token_audience_invalid")
        return Principal.from_claims(claims, issuer=self.issuer)

    authenticate = verify


__all__ = ["AuthenticationError", "Principal", "TokenProvider"]
