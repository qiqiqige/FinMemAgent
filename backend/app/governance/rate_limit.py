"""Deterministic in-process token bucket rate limiting."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class RateLimitKey:
    workspace_id: str = ""
    subject: str = ""
    route: str = ""

    def canonical(self) -> str:
        return "|".join(
            (
                str(self.workspace_id or "").strip(),
                str(self.subject or "").strip(),
                str(self.route or "").strip(),
            )
        )


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    remaining: float
    reset_at: float
    retry_after: float = 0.0
    reason: str = ""
    key: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "remaining": self.remaining,
            "reset_at": self.reset_at,
            "retry_after": self.retry_after,
            "reason": self.reason,
            "key": self.key,
        }


@dataclass
class _Bucket:
    tokens: float
    updated_at: float


class TokenBucketLimiter:
    def __init__(
        self,
        *,
        capacity: float = 60.0,
        refill_rate_per_second: float = 1.0,
        fail_mode: str = "closed",
        available: bool = True,
        clock: Optional[Any] = None,
    ) -> None:
        if capacity <= 0 or refill_rate_per_second <= 0:
            raise ValueError("rate_limit_parameters_must_be_positive")
        normalized = str(fail_mode or "closed").lower()
        if normalized not in {"closed", "open"}:
            raise ValueError("rate_limit_fail_mode_invalid")
        self.capacity = float(capacity)
        self.refill_rate_per_second = float(refill_rate_per_second)
        self.fail_mode = normalized
        self.available = bool(available)
        self.clock = clock or time.monotonic
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def _now(self, now: Optional[float]) -> float:
        return float(now if now is not None else self.clock())

    def check(
        self,
        key: RateLimitKey | str,
        *,
        cost_units: float = 1.0,
        now: Optional[float] = None,
    ) -> RateLimitDecision:
        canonical = key.canonical() if isinstance(key, RateLimitKey) else str(key)
        cost = float(cost_units)
        current = self._now(now)
        if cost <= 0:
            raise ValueError("rate_limit_cost_must_be_positive")
        if not self.available:
            if self.fail_mode == "open":
                return RateLimitDecision(True, self.capacity, current, 0.0, "backend_unavailable_fallback", canonical)
            return RateLimitDecision(False, 0.0, current, 0.0, "limiter_unavailable", canonical)
        with self._lock:
            bucket = self._buckets.get(canonical)
            if bucket is None:
                bucket = _Bucket(tokens=self.capacity, updated_at=current)
                self._buckets[canonical] = bucket
            elapsed = max(0.0, current - bucket.updated_at)
            bucket.tokens = min(self.capacity, bucket.tokens + elapsed * self.refill_rate_per_second)
            bucket.updated_at = current
            if bucket.tokens >= cost:
                bucket.tokens -= cost
                return RateLimitDecision(True, bucket.tokens, current + (self.capacity - bucket.tokens) / self.refill_rate_per_second, 0.0, "allowed", canonical)
            deficit = cost - bucket.tokens
            retry_after = deficit / self.refill_rate_per_second
            return RateLimitDecision(False, bucket.tokens, current + retry_after, retry_after, "rate_limit_exceeded", canonical)

    consume = check

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


__all__ = ["RateLimitDecision", "RateLimitKey", "TokenBucketLimiter"]
