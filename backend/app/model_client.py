from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class OpenAICompatibleClient:
    """Thin client for vLLM or another OpenAI-compatible Qwen endpoint."""

    base_url: str
    model: str
    api_key: str = ""
    timeout_seconds: int = 60
    enabled: bool = False

    def __post_init__(self) -> None:
        if not self.api_key:
            object.__setattr__(self, "api_key", os.getenv("MODEL_API_KEY", "local-dev"))
        if not self.enabled:
            object.__setattr__(self, "enabled", os.getenv("ENABLE_MODEL_CALLS", "0") == "1")

    def chat(
        self,
        messages: list[dict[str, str]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        if not self.enabled:
            return {
                "dry_run": True,
                "model": self.model,
                "choices": [],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            }
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        request = urllib.request.Request(
            self.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError(f"model endpoint unavailable: {self.base_url}") from exc

    def health(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "enabled": self.enabled,
            "model": self.model,
            "base_url": self.base_url,
            "api_key_configured": bool(self.api_key and self.api_key != "local-dev"),
        }
        if not self.enabled:
            result.update({"ok": True, "status": "disabled", "detail": "set ENABLE_MODEL_CALLS=1 to call endpoint"})
            return result
        request = urllib.request.Request(self.base_url.rstrip("/") + "/models", method="GET")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                result.update({"ok": True, "status": response.status, "payload": json.loads(response.read().decode("utf-8"))})
        except Exception as exc:
            result.update({"ok": False, "status": "unavailable", "error": type(exc).__name__})
        return result
