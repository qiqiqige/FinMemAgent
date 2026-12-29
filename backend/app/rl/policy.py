from __future__ import annotations

import random
from collections import defaultdict


class EpsilonGreedyRouter:
    """Offline-safe first policy for choosing the next Agent tool.

    It is intentionally small. The production path can replace it with a learned
    policy after the same action and safety contracts are proven on replay data.
    """

    def __init__(self, actions: list[str], epsilon: float = 0.1, seed: int = 7) -> None:
        if not actions:
            raise ValueError("actions cannot be empty")
        self.actions = tuple(actions)
        self.epsilon = max(0.0, min(1.0, epsilon))
        self._values: dict[tuple[str, str], float] = defaultdict(float)
        self._counts: dict[tuple[str, str], int] = defaultdict(int)
        self._random = random.Random(seed)

    def select(self, state_id: str, allowed_actions: list[str] | None = None) -> str:
        allowed = tuple(action for action in (allowed_actions or self.actions) if action in self.actions)
        if not allowed:
            raise ValueError("no allowed action")
        if self._random.random() < self.epsilon:
            return self._random.choice(allowed)
        return max(allowed, key=lambda action: self._values[(state_id, action)])

    def update(self, state_id: str, action: str, reward: float) -> None:
        if action not in self.actions:
            raise ValueError(f"unknown action: {action}")
        key = (state_id, action)
        count = self._counts[key] + 1
        self._counts[key] = count
        old = self._values[key]
        self._values[key] = old + (reward - old) / count
