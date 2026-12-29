from __future__ import annotations

"""Explicit infrastructure readiness reporting.

The local JSON document store and lexical index remain the tested development
path. This module makes production service configuration visible without
claiming that a network dependency is healthy merely because its URL exists.
"""

import importlib.util
from typing import Any


def _package_available(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def infrastructure_status(settings: Any) -> dict[str, Any]:
    services = {
        "postgresql_checkpoint": {
            "configured": bool(getattr(settings, "postgres_dsn", "")),
            "dsn_env": "POSTGRES_DSN",
            "driver_available": _package_available("psycopg"),
        },
        "redis_cache": {
            "configured": bool(getattr(settings, "redis_url", "")),
            "url_env": "REDIS_URL",
            "driver_available": _package_available("redis"),
        },
        "qdrant": {
            "configured": bool(getattr(settings, "qdrant_url", "")),
            "url_env": "QDRANT_URL",
            "driver_available": _package_available("qdrant_client"),
        },
        "observability": {
            "configured": bool(getattr(settings, "observability_endpoint", "")),
            "endpoint_env": "OBSERVABILITY_ENDPOINT",
            "trace_store": "runtime/traces.jsonl",
        },
    }
    return {
        "status": "configured" if any(item.get("configured") for item in services.values()) else "local_only",
        "services": services,
        "network_probe": False,
        "detail": "URL configuration is reported without claiming remote service health",
    }
