from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RESULT = ROOT / "results" / "smoke-report.json"


def main() -> int:
    from backend.app.infra.fault_injection import FaultInjector, FaultSpec, redact_fault_metadata
    from backend.app.infra.pool_governance import PoolConfig, PoolExhaustedError, PoolManager, PoolUnavailableError

    configs = {
        "qdrant": PoolConfig("qdrant", max_size=1, fail_mode="fail_closed", endpoint="http://qdrant"),
        "redis": PoolConfig("redis", max_size=1, fail_mode="fail_open", endpoint="redis://redis"),
        "postgresql": PoolConfig("postgresql", max_size=1, fail_mode="fail_closed", endpoint="postgresql://db"),
    }
    managers = {name: PoolManager(config) for name, config in configs.items()}
    healthy = {}
    leases = {}
    for backend, manager in managers.items():
        lease = manager.acquire(request_id=f"healthy-{backend}")
        leases[backend] = lease
        healthy[backend] = not lease.degraded and manager.health().reachable
        lease.release()

    held = managers["postgresql"].acquire(request_id="held")
    pool_exhausted = False
    try:
        managers["postgresql"].acquire(request_id="second", timeout_seconds=0.01)
    except PoolExhaustedError:
        pool_exhausted = True
    held.release()

    managers["redis"].set_reachable(False, error="redis_down")
    redis_fallback = managers["redis"].acquire(request_id="redis-fallback").fallback
    managers["qdrant"].set_reachable(False, error="qdrant_down")
    qdrant_fail_closed = False
    try:
        managers["qdrant"].acquire(request_id="qdrant-down")
    except PoolUnavailableError:
        qdrant_fail_closed = True
    managers["postgresql"].set_reachable(False, error="postgres_down")
    postgres_fail_closed = False
    try:
        managers["postgresql"].acquire(request_id="postgres-down")
    except PoolUnavailableError:
        postgres_fail_closed = True

    injector = FaultInjector(enabled=True, sleeper=lambda _: None)
    injector.add(FaultSpec("qdrant", "read", error_code="upstream_unavailable", remaining_calls=1, metadata={"url": "secret-url", "token": "secret-token"}))
    injected = injector.apply("qdrant", "read", request_id="fault-1")
    recovered = injector.apply("qdrant", "read", request_id="fault-2")
    redacted = redact_fault_metadata({"url": "https://secret", "nested": {"password": "pw", "value": "ok"}})
    release_idempotent = leases["qdrant"].release() is False
    report = {
        "backend_count": len(managers),
        "pool_acquire_success_rate": sum(healthy.values()) / len(healthy),
        "pool_release_idempotent_rate": 1.0 if release_idempotent else 0.0,
        "pool_exhausted_detected": pool_exhausted,
        "health_degraded_detection_rate": 1.0 if not managers["qdrant"].health().reachable else 0.0,
        "redis_fail_open": redis_fallback,
        "qdrant_fail_closed": qdrant_fail_closed,
        "postgresql_fail_closed": postgres_fail_closed,
        "fail_mode_correctness": 1.0 if redis_fallback and qdrant_fail_closed and postgres_fail_closed else 0.0,
        "fault_injected": injected.injected,
        "fault_injection_recovery_rate": 1.0 if injected.injected and not recovered.injected else 0.0,
        "secret_redaction_pass_rate": 1.0 if "secret" not in json.dumps(redacted) and "pw" not in json.dumps(redacted) else 0.0,
        "real_backend_connections": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic pool and fault injection smoke only",
            "No Qdrant, Redis or PostgreSQL server was contacted",
            "Fault injection is explicitly enabled for this fake backend test",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
