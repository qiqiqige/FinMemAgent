from __future__ import annotations

from collections.abc import Iterable

from backend.app.compression.context_policy import ContextCompressor


def select_evidence(
    candidates: Iterable[dict],
    required_facts: set[str] | None,
    token_budget: int,
    max_items: int = 12,
) -> list[dict]:
    """Greedy evidence selection with fact coverage and document diversity.

    This policy is deterministic, auditable, and can later become the action policy
    optimized by the Agentic RL loop.
    """
    return ContextCompressor(max_items=max_items).pack(
        candidates,
        required_facts=required_facts,
        token_budget=token_budget,
        max_items=max_items,
    ).selected
