from backend.app.infra.fault_injection import FaultInjector, FaultSpec, classify_backend_failure, redact_fault_metadata
from backend.app.infra.pool_governance import PoolConfig, PoolExhaustedError, PoolManager, PoolUnavailableError


def test_pool_acquire_release_is_idempotent_and_health_metadata_is_redacted():
    manager = PoolManager(PoolConfig("redis", max_size=1, fail_mode="fail_open", endpoint="redis://secret"))
    lease = manager.acquire(request_id="r1")
    assert manager.health().in_use == 1
    assert lease.release() is True
    assert lease.release() is False
    assert manager.health().in_use == 0
    assert "redis://secret" not in str(PoolConfig("redis", endpoint="redis://secret").to_dict())


def test_pool_exhaustion_and_fail_modes():
    manager = PoolManager(PoolConfig("postgresql", max_size=1, acquire_timeout_seconds=0.001))
    lease = manager.acquire()
    try:
        try:
            manager.acquire(timeout_seconds=0.001)
        except PoolExhaustedError as exc:
            assert exc.code == "pool_exhausted"
        else:
            raise AssertionError("pool should be exhausted")
    finally:
        lease.release()
    manager.set_reachable(False)
    try:
        manager.acquire()
    except PoolUnavailableError as exc:
        assert exc.code == "backend_unavailable"
    else:
        raise AssertionError("fail-closed pool should reject")
    fallback = PoolManager(PoolConfig("redis", max_size=1, fail_mode="fail_open"))
    fallback.set_reachable(False)
    assert fallback.acquire().fallback is True


def test_fault_injection_is_finite_retryable_and_redacted():
    injector = FaultInjector(enabled=True, sleeper=lambda _: None)
    injector.add(FaultSpec("qdrant", "read", error_code="timeout", remaining_calls=1, metadata={"password": "pw"}))
    first = injector.apply("qdrant", "read", request_id="r1")
    second = injector.apply("qdrant", "read", request_id="r2")
    assert first.injected and first.retryable and not second.injected
    assert "pw" not in str(first.metadata)
    assert classify_backend_failure("redis", "read").fail_mode == "fail_open"
    assert classify_backend_failure("qdrant", "write").fail_mode == "fail_closed"
    assert redact_fault_metadata({"token": "secret", "nested": {"value": "ok"}})["token"] == "[redacted]"
