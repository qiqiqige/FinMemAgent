import asyncio

import pytest

from backend.app.governance.rate_limit import RateLimitKey, TokenBucketLimiter
from backend.app.governance.request_context import GovernanceError, RequestContext
from backend.app.governance.secrets import EnvironmentSecretProvider, SecretRef, SecretResolutionError, redact_secrets
from backend.app.governance.timeout_policy import TimeoutPolicy, run_with_timeout


def test_secret_resolution_metadata_and_redaction():
    provider = EnvironmentSecretProvider({"API_KEY": "secret-value"})
    value = provider.resolve(SecretRef("API_KEY"))
    assert "value" not in value.to_dict()
    assert "secret-value" not in str(redact_secrets({"key": "secret-value"}, ["secret-value"]))
    with pytest.raises(SecretResolutionError, match="secret resolution failed"):
        provider.resolve(SecretRef("MISSING"))


def test_token_bucket_isolates_workspace_keys():
    limiter = TokenBucketLimiter(capacity=1, refill_rate_per_second=1, clock=lambda: 0.0)
    first = limiter.check(RateLimitKey("ws-a", "u", "/chat"), now=0)
    second = limiter.check(RateLimitKey("ws-a", "u", "/chat"), now=0)
    other = limiter.check(RateLimitKey("ws-b", "u", "/chat"), now=0)
    assert first.allowed and not second.allowed and other.allowed


def test_cancellation_deadline_and_retry_policy():
    context = RequestContext.from_timeout(0, request_id="r")
    with pytest.raises(GovernanceError) as deadline:
        context.check()
    assert deadline.value.code == "deadline_exceeded"
    context = RequestContext(request_id="r2")
    context.cancel("client_disconnect")
    with pytest.raises(GovernanceError) as cancelled:
        context.check()
    assert cancelled.value.code == "client_disconnect"
    policy = TimeoutPolicy(max_retries=1)
    assert policy.can_retry(GovernanceError("upstream_unavailable", retryable=True), 0)
    assert not policy.can_retry(GovernanceError("auth_denied", retryable=True), 0)


def test_async_timeout_is_enforced():
    async def slow():
        await asyncio.sleep(0.02)
        return "done"

    async def run():
        context = RequestContext.from_timeout(0.005, request_id="r3")
        with pytest.raises(GovernanceError):
            await run_with_timeout(slow(), context)

    asyncio.run(run())
