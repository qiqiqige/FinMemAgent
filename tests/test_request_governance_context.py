import asyncio

import pytest

from backend.app.governance import GovernanceError, RequestContext, TimeoutPolicy, run_with_timeout


def test_parent_cancellation_propagates_to_child():
    parent = RequestContext.from_timeout(5, request_id="req-1", workspace_id="ws-1")
    child = parent.child(route="retrieval", timeout_seconds=2)
    parent.cancel("client_disconnected")
    assert child.cancelled
    with pytest.raises(GovernanceError) as exc:
        child.check()
    assert exc.value.code == "client_disconnected"
    assert exc.value.status_code == 499


def test_deadline_is_inherited_and_never_extended():
    parent = RequestContext.from_timeout(0.01, request_id="req-2")
    child = parent.child(route="tool", timeout_seconds=60)
    assert child.remaining_seconds() is not None
    assert child.remaining_seconds() <= 0.02
    asyncio.run(asyncio.sleep(0.02))
    with pytest.raises(GovernanceError, match="deadline"):
        child.check()


def test_timeout_policy_retry_routing():
    policy = TimeoutPolicy(max_retries=2, backoff_seconds=0.1)
    assert policy.timeout_for("agent") == 30.0
    assert policy.can_retry(GovernanceError.timeout(), 0)
    assert not policy.can_retry(GovernanceError("scope_denied"), 0)
    assert not policy.can_retry(GovernanceError.timeout(), 2)
    assert policy.backoff(2) == 0.4


async def _slow_operation():
    await asyncio.sleep(0.05)
    return "done"


def test_run_with_timeout_enforces_operation_deadline():
    context = RequestContext.from_timeout(1, request_id="req-3")
    policy = TimeoutPolicy(tool_timeout_seconds=0.01)
    with pytest.raises(GovernanceError) as exc:
        asyncio.run(run_with_timeout(_slow_operation(), context, policy=policy, operation_name="tool"))
    assert exc.value.code == "operation_timeout"
    assert exc.value.retryable is True
