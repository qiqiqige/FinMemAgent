from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


@dataclass
class BudgetLedger:
    budget: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    tool_tokens: int = 0
    events: list[dict[str, int | str]] = field(default_factory=list)

    @property
    def used(self) -> int:
        return self.prompt_tokens + self.completion_tokens + self.tool_tokens

    @property
    def remaining(self) -> int:
        return max(0, self.budget - self.used)

    def can_spend(self, amount: int, reserve: int = 0) -> bool:
        return amount >= 0 and self.used + amount + reserve <= self.budget

    def record(self, stage: str, prompt: int = 0, completion: int = 0, tool: int = 0) -> None:
        values = [prompt, completion, tool]
        if any(value < 0 for value in values):
            raise ValueError("token counts cannot be negative")
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.tool_tokens += tool
        self.events.append(
            {"stage": stage, "prompt": prompt, "completion": completion, "tool": tool, "total": sum(values)}
        )


def estimate_tokens(text: str) -> int:
    """Fast conservative estimate used before a tokenizer is wired in."""
    if not text:
        return 0
    # Chinese financial text averages close to one token per character in many APIs.
    return max(1, (len(text) + 2) // 3)


def select_by_budget(items: Iterable[dict], budget: int, key: str = "token_count") -> list[dict]:
    selected: list[dict] = []
    spent = 0
    for item in items:
        amount = int(item.get(key, 0))
        if amount < 0:
            continue
        if spent + amount > budget:
            continue
        selected.append(item)
        spent += amount
    return selected
