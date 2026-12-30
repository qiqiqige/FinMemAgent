from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type
    handler: Callable[[Any], Any]
    idempotent: bool = True
    timeout_seconds: int = 20


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"duplicate tool: {spec.name}")
        self._tools[spec.name] = spec

    def manifest(self) -> list[dict[str, str]]:
        return [
            {"name": item.name, "description": item.description}
            for item in self._tools.values()
        ]

    def invoke(self, name: str, payload: dict) -> Any:
        spec = self._tools.get(name)
        if spec is None:
            raise KeyError(f"unknown tool: {name}")
        arguments = spec.input_model.model_validate(payload)
        return spec.handler(arguments)
