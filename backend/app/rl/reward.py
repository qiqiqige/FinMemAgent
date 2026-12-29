from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RewardWeights:
    correctness: float = 2.0
    citation_support: float = 1.5
    coverage: float = 0.8
    token_cost: float = 0.6
    latency: float = 0.2
    invalid_tool_call: float = 1.0
    unsupported_claim: float = 1.5


def compute_reward(
    *,
    correctness: float,
    citation_support: float,
    coverage: float,
    total_tokens: int,
    token_budget: int,
    latency_ms: int,
    invalid_tool_calls: int,
    unsupported_claim_rate: float,
    weights: RewardWeights | None = None,
) -> float:
    w = weights or RewardWeights()
    budget_ratio = min(1.0, max(0.0, total_tokens / max(1, token_budget)))
    latency_ratio = min(1.0, max(0.0, latency_ms / 10000.0))
    reward = (
        w.correctness * correctness
        + w.citation_support * citation_support
        + w.coverage * coverage
        - w.token_cost * budget_ratio
        - w.latency * latency_ratio
        - w.invalid_tool_call * invalid_tool_calls
        - w.unsupported_claim * unsupported_claim_rate
    )
    return round(reward, 6)
