"""FastAPI-compatible authentication dependencies."""
from __future__ import annotations

from typing import Callable, Optional

try:
    from fastapi import Header, HTTPException
except ImportError:  # pragma: no cover
    Header = None  # type: ignore
    HTTPException = RuntimeError  # type: ignore

from .token_provider import AuthenticationError, Principal, TokenProvider


def _bearer_value(authorization: Optional[str]) -> str:
    raw = str(authorization or "").strip()
    if not raw:
        raise AuthenticationError("authorization_header_missing")
    scheme, _, value = raw.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        raise AuthenticationError("authorization_scheme_invalid")
    return value.strip()


def authenticate_request(
    authorization: Optional[str],
    *,
    provider: TokenProvider,
    workspace_id: Optional[str] = None,
    required_scope: Optional[str] = None,
) -> Principal:
    principal = provider.verify(_bearer_value(authorization))
    if workspace_id:
        if workspace_id not in principal.workspace_ids:
            raise AuthenticationError("workspace_membership_denied")
    if required_scope and required_scope not in principal.scopes and "*" not in principal.scopes:
        raise AuthenticationError("scope_denied")
    return principal


def build_auth_dependency(
    provider: TokenProvider,
    *,
    required_scope: Optional[str] = None,
) -> Callable[..., Principal]:
    """Return a FastAPI dependency with bearer and workspace header checks."""

    def dependency(
        authorization: Optional[str] = Header(default=None),
        x_workspace_id: Optional[str] = Header(default=None),
    ) -> Principal:
        try:
            return authenticate_request(
                authorization,
                provider=provider,
                workspace_id=x_workspace_id,
                required_scope=required_scope,
            )
        except AuthenticationError as exc:
            if HTTPException is RuntimeError:
                raise
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    return dependency


def require_scope(provider: TokenProvider, scope: str) -> Callable[..., Principal]:
    return build_auth_dependency(provider, required_scope=scope)


__all__ = ["authenticate_request", "build_auth_dependency", "require_scope"]
