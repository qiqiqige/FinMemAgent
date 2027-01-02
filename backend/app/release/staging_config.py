"""Validated, redacted staging configuration contracts."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping


class StagingConfigError(ValueError):
    pass


_SECRET_PATTERN = re.compile(r"(?:sk-[A-Za-z0-9_-]+|Bearer\s+[A-Za-z0-9._-]+|[A-Za-z0-9+/]{24,}={0,2})")


def _redact(value: Any) -> Any:
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            key_text = str(key).lower()
            # Secret references are identifiers, not credentials. Keep the
            # names visible so a staging manifest can be audited while still
            # redacting actual key/token/password fields.
            if key_text == "secret_refs":
                result[str(key)] = [str(ref) for ref in item] if isinstance(item, (list, tuple)) else item
            elif any(word in key_text for word in ("key", "token", "secret", "password", "authorization")):
                result[str(key)] = "[redacted]"
            else:
                result[str(key)] = _redact(item)
        return result
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        return _SECRET_PATTERN.sub("[redacted]", value)
    return value


@dataclass(frozen=True)
class StagingConfig:
    environment: str = "staging"
    api_base_url: str = ""
    model_endpoint: str = ""
    observability_endpoint: str = ""
    health_timeout_seconds: float = 10.0
    secret_refs: tuple[str, ...] = ()
    image_ref: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "environment", str(self.environment or "").strip().lower())
        object.__setattr__(self, "secret_refs", tuple(dict.fromkeys(str(item).strip() for item in self.secret_refs if str(item).strip())))
        object.__setattr__(self, "health_timeout_seconds", max(0.1, float(self.health_timeout_seconds)))
        object.__setattr__(self, "metadata", dict(self.metadata or {}))

    def validate(self, *, production: bool = False) -> list[str]:
        reasons: list[str] = []
        for field_name in ("api_base_url", "model_endpoint"):
            if not getattr(self, field_name).strip():
                reasons.append(f"{field_name}_missing")
        if not self.observability_endpoint.strip():
            reasons.append("observability_endpoint_missing")
        if not self.secret_refs:
            reasons.append("secret_refs_missing")
        if not self.image_ref.strip():
            reasons.append("image_ref_missing")
        if self.image_ref.strip().lower().endswith(":latest"):
            reasons.append("mutable_image_tag")
        if production and self.environment not in {"production", "prod"}:
            reasons.append("environment_mismatch")
        if production and any(value in str(asdict(self)).lower() for value in ("sk-", "password=", "bearer ")):
            reasons.append("plaintext_secret_detected")
        return list(dict.fromkeys(reasons))

    @property
    def valid(self) -> bool:
        return not self.validate()

    def to_dict(self, *, redact: bool = True) -> dict[str, Any]:
        payload = asdict(self)
        payload["secret_refs"] = list(self.secret_refs)
        return _redact(payload) if redact else payload

    @classmethod
    def from_mapping(cls, payload: Mapping[str, Any]) -> "StagingConfig":
        fields = {name: payload[name] for name in cls.__dataclass_fields__ if name in payload}
        return cls(**fields)


__all__ = ["StagingConfig", "StagingConfigError"]
