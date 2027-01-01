"""Timeout and retry policies for agent and tool calls."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Awaitable, Optional

from .request_context import GovernanceError, RequestContext


@dataclass(frozen=True)
class TimeoutPolicy:
    route_timeout_seconds: float = 60.0
    agent_timeout_seconds: float = 30.0
    tool_timeout_seconds: float = 15.0
    grace_period_seconds: float = 0.25
    max_retries: int = 2
    backoff_seconds: float = 0.1
    retryable_codes: frozenset[str] = field(default_factory=lambda: frozenset({"deadline_exceeded", "operation_timeout", "upstream_unavailable", "rate_limited"}))
    non_retryable_codes: frozenset[str] = field(default_factory=lambda: frozenset({"auth_denied", "scope_denied", "invalid_request", "evidence_gate_failed", "request_cancelled"}))

    def timeout_for(self, operation: str) -> float:
        key = str(operation or "tool").lower()
        if key == "route":
            return max(0.0, float(self.route_timeout_seconds))
        if key == "agent":
            return max(0.0, float(self.agent_timeout_seconds))
        return max(0.0, float(self.tool_timeout_seconds))

    def child_context(self, context: RequestContext, operation: str, *, request_id: str = "") -> RequestContext:
        return context.child(route=operation, timeout_seconds=self.timeout_for(operation), request_id=request_id)

    def can_retry(self, error: GovernanceError, attempt: int) -> bool:
        if attempt < 0 or attempt >= max(0, int(self.max_retries)):
            return False
        if error.code in self.non_retryable_codes:
            return False
        return bool(error.retryable or error.code in self.retryable_codes)

    def backoff(self, attempt: int) -> float:
        return max(0.0, float(self.backoff_seconds)) * (2 ** max(0, int(attempt)))


async def run_with_timeout(operation: Awaitable[Any], context: RequestContext, *, policy: Optional[TimeoutPolicy] = None, operation_name: str = "tool") -> Any:
    active_policy = policy or TimeoutPolicy()
    context.check()
    timeout = active_policy.timeout_for(operation_name)
    remaining = context.remaining_seconds()
    if remaining is not None:
        timeout = min(timeout, remaining)
    if timeout <= 0:
        context.check()
        raise GovernanceError.timeout(context.request_id, operation_name)
    try:
        result = await asyncio.wait_for(operation, timeout=timeout)
    except asyncio.TimeoutError as exc:
        if context.deadline_exceeded:
            raise GovernanceError.deadline(context.request_id) from exc
        raise GovernanceError.timeout(context.request_id, operation_name) from exc
    context.check()
    return result


__all__ = ["TimeoutPolicy", "run_with_timeout"]
