from backend.app.governance.rate_limit import RateLimitKey, TokenBucketLimiter
from backend.app.governance.secrets import (
    EnvironmentSecretProvider,
    SecretRef,
    SecretResolutionError,
    SecretValue,
    redact_secrets,
)


def test_environment_secret_metadata_does_not_expose_value():
    env = {"API_TOKEN": "sensitive-value", "API_TOKEN_VERSION": "v2"}
    value = EnvironmentSecretProvider(env, mode="production").resolve(SecretRef("API_TOKEN"))
    assert isinstance(value, SecretValue)
    assert value.to_dict()["version"] == "v2"
    assert "sensitive-value" not in value.to_dict()
    assert value.to_dict(include_value=True)["value"] == "sensitive-value"


def test_missing_and_expired_secret_are_rejected():
    provider = EnvironmentSecretProvider({"TOKEN": "value", "TOKEN_EXPIRES_AT": "100"}, mode="production", now=101)
    try:
        provider.resolve(SecretRef("TOKEN"))
    except SecretResolutionError as exc:
        assert exc.code == "secret_expired"
    else:
        raise AssertionError("expired secret was accepted")
    try:
        provider.resolve(SecretRef("MISSING"))
    except SecretResolutionError as exc:
        assert exc.code == "secret_missing"
    else:
        raise AssertionError("missing secret was accepted")


def test_redaction_masks_values_and_sensitive_keys():
    payload = {"api_key": "sensitive-value", "text": "prefix sensitive-value suffix", "nested": ["sensitive-value"]}
    redacted = redact_secrets(payload, ["sensitive-value"])
    assert redacted["api_key"] == "[REDACTED]"
    assert "sensitive-value" not in repr(redacted)


def test_rate_limit_isolated_by_workspace_subject_and_route():
    limiter = TokenBucketLimiter(capacity=2, refill_rate_per_second=1, clock=lambda: 0.0)
    first = limiter.check(RateLimitKey("ws-a", "alice", "/chat"), now=0)
    second = limiter.check(RateLimitKey("ws-a", "alice", "/chat"), now=0)
    denied = limiter.check(RateLimitKey("ws-a", "alice", "/chat"), now=0)
    separate_workspace = limiter.check(RateLimitKey("ws-b", "alice", "/chat"), now=0)
    separate_route = limiter.check(RateLimitKey("ws-a", "alice", "/health"), now=0)
    assert first.allowed and second.allowed and not denied.allowed
    assert separate_workspace.allowed and separate_route.allowed


def test_rate_limit_refills_and_fail_closed_or_open():
    limiter = TokenBucketLimiter(capacity=1, refill_rate_per_second=1)
    key = RateLimitKey("ws", "user", "/chat")
    assert limiter.check(key, now=0).allowed
    assert not limiter.check(key, now=0).allowed
    assert limiter.check(key, now=1).allowed
    assert not TokenBucketLimiter(available=False, fail_mode="closed").check(key).allowed
    assert TokenBucketLimiter(available=False, fail_mode="open").check(key).allowed
