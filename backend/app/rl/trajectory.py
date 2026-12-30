from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class AgentStep:
    state_id: str
    action: str
    observation: dict[str, Any]
    reward: float
    done: bool
    token_used: int


def validate_trajectory(steps: list[AgentStep]) -> None:
    if not steps:
        raise ValueError("trajectory cannot be empty")
    if not steps[-1].done:
        raise ValueError("trajectory must end with done=True")
    if any(step.token_used < 0 for step in steps):
        raise ValueError("token_used cannot be negative")


def serialize_trajectory(steps: list[AgentStep]) -> list[dict[str, Any]]:
    validate_trajectory(steps)
    return [asdict(step) for step in steps]
