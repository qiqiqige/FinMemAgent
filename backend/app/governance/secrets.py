"""Secret resolution and redaction boundaries.

The default provider reads process environment values. It returns metadata that
is safe to put into traces while keeping the secret value out of dictionaries,
logs and JSON serialization unless a caller explicitly requests the value.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, MutableMapping, Optional, Sequence


class SecretResolutionError(RuntimeError):
    """Raised when a required secret cannot be resolved safely."""

    def __init__(self, code: str, name: str, message: str = "") -> None:
        self.code = str(code)
        self.name = str(name)
        super().__init__(message or f"secret resolution failed: {code}")


@dataclass(frozen=True)
class SecretRef:
    name: str
    version: str = ""
    purpose: str = ""
    required: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", str(self.name or "").strip())
        object.__setattr__(self, "version", str(self.version or "").strip())
        object.__setattr__(self, "purpose", str(self.purpose or "").strip())
        if not self.name:
            raise ValueError("secret_name_required")

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "purpose": self.purpose,
            "required": self.required,
        }


@dataclass(frozen=True)
class SecretValue:
    """Resolved secret with a value-safe metadata representation."""

    value: str
    version: str = ""
    source: str = "env"
    expires_at: Optional[float] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def expired(self) -> bool:
        return self.expires_at is not None and time.time() >= float(self.expires_at)

    def to_dict(self, *, include_value: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "version": self.version,
            "source": self.source,
            "expires_at": self.expires_at,
            "expired": self.expired,
            "metadata": dict(self.metadata),
        }
        if include_value:
            payload["value"] = self.value
        return payload


def _parse_expiry(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        numeric = float(value)
        if numeric > 0:
            return numeric
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError as exc:
        raise SecretResolutionError("invalid_expiry", "", "secret expiry is invalid") from exc


class EnvironmentSecretProvider:
    """Resolve secrets from an explicit mapping or process environment."""

    def __init__(
        self,
        environ: Optional[Mapping[str, str]] = None,
        *,
        prefix: str = "",
        mode: Optional[str] = None,
        allow_dev_fallback: bool = False,
        now: Optional[float] = None,
    ) -> None:
        self.environ = environ if environ is not None else os.environ
        self.prefix = str(prefix or "")
        self.mode = str(mode or os.getenv("AUTH_MODE", "dev")).strip().lower()
        self.allow_dev_fallback = bool(allow_dev_fallback)
        self.now = now

    @property
    def production(self) -> bool:
        return self.mode in {"prod", "production", "oidc"}

    def _candidate_names(self, ref: SecretRef) -> Sequence[str]:
        normalized = ref.name.upper().replace("-", "_")
        names = [ref.name, normalized]
        if self.prefix:
            names = [f"{self.prefix}{ref.name}", f"{self.prefix}{normalized}"] + names
        names.extend([f"SECRET_{normalized}", f"{normalized}_SECRET"])
        return tuple(dict.fromkeys(names))

    def resolve(self, ref: SecretRef | str) -> Optional[SecretValue]:
        reference = ref if isinstance(ref, SecretRef) else SecretRef(str(ref))
        value = None
        for name in self._candidate_names(reference):
            if name in self.environ:
                value = self.environ.get(name)
                break
        if value in (None, ""):
            if reference.required:
                raise SecretResolutionError("secret_missing", reference.name)
            return None
        version_name = f"{name}_VERSION"
        expiry_name = f"{name}_EXPIRES_AT"
        version = str(self.environ.get(version_name, reference.version) or reference.version)
        expires_at = _parse_expiry(self.environ.get(expiry_name))
        if expires_at is not None and (self.now if self.now is not None else time.time()) >= expires_at:
            raise SecretResolutionError("secret_expired", reference.name)
        return SecretValue(
            value=str(value),
            version=version,
            source="env",
            expires_at=expires_at,
            metadata={"name": reference.name, "purpose": reference.purpose},
        )

    get = resolve


class InMemorySecretProvider:
    """Small provider for tests and local smoke fixtures."""

    def __init__(self, values: Optional[Mapping[str, SecretValue | str]] = None) -> None:
        self.values = dict(values or {})

    def resolve(self, ref: SecretRef | str) -> Optional[SecretValue]:
        reference = ref if isinstance(ref, SecretRef) else SecretRef(str(ref))
        value = self.values.get(reference.name)
        if value is None:
            if reference.required:
                raise SecretResolutionError("secret_missing", reference.name)
            return None
        result = value if isinstance(value, SecretValue) else SecretValue(str(value), source="memory")
        if result.expired:
            raise SecretResolutionError("secret_expired", reference.name)
        return result

    get = resolve


def redact_secrets(value: Any, secret_values: Sequence[str] = ()) -> Any:
    """Recursively remove known secret values from mappings and text."""

    replacements = [str(item) for item in secret_values if str(item)]

    def redact_text(text: str) -> str:
        result = text
        for secret in replacements:
            result = result.replace(secret, "[REDACTED]")
        return result

    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        output: MutableMapping[str, Any] = {}
        for key, item in value.items():
            key_text = str(key).lower()
            if any(part in key_text for part in ("secret", "password", "api_key", "token")):
                output[str(key)] = "[REDACTED]"
            else:
                output[str(key)] = redact_secrets(item, replacements)
        return dict(output)
    if isinstance(value, list):
        return [redact_secrets(item, replacements) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_secrets(item, replacements) for item in value)
    return value


__all__ = [
    "EnvironmentSecretProvider",
    "InMemorySecretProvider",
    "SecretRef",
    "SecretResolutionError",
    "SecretValue",
    "redact_secrets",
]
