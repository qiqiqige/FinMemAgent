from __future__ import annotations

"""Redis cache for deterministic retrieval results."""

import json
from dataclasses import dataclass
from typing import Any


@dataclass
class RedisEvidenceCache:
    url: str = ""
    ttl_seconds: int = 900

    def __post_init__(self) -> None:
        self._client: Any | None = None
        self.last_error: str | None = None
        if self.url:
            import redis

            self._client = redis.Redis.from_url(self.url, decode_responses=True)

    @property
    def enabled(self) -> bool:
        return self._client is not None

    def get_json(self, key: str) -> Any | None:
        if not self._client:
            return None
        try:
            raw = self._client.get(key)
            return json.loads(raw) if raw else None
        except Exception as exc:
            self.last_error = type(exc).__name__
            raise RuntimeError("Redis cache is configured but unavailable") from exc

    def set_json(self, key: str, value: Any) -> None:
        if not self._client:
            return
        try:
            self._client.setex(key, self.ttl_seconds, json.dumps(value, ensure_ascii=False))
        except Exception as exc:
            self.last_error = type(exc).__name__
            raise RuntimeError("Redis cache is configured but unavailable") from exc

    def health(self) -> dict[str, Any]:
        result: dict[str, Any] = {"configured": self.enabled, "url_configured": bool(self.url)}
        if not self._client:
            result.update({"ok": True, "status": "disabled"})
            return result
        try:
            result.update({"ok": bool(self._client.ping()), "status": "reachable"})
        except Exception as exc:
            result.update({"ok": False, "status": "unavailable", "error": type(exc).__name__})
        return result
