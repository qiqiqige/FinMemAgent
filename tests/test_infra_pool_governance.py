import pytest

from backend.app.infra.pool_governance import (
    PoolConfig,
    PoolExhaustedError,
    PoolManager,
    PoolUnavailableError,
)


def test_acquire_release_is_idempotent_and_health_tracks_usage():
    pool = PoolManager(PoolConfig("redis", min_size=1, max_size=1, acquire_timeout_seconds=0))
    lease = pool.acquire(request_id="req-1")
    assert pool.health().in_use == 1
    assert lease.release() is True
    assert lease.release() is False
    assert pool.health().available == 1


def test_pool_exhaustion_is_bounded():
    pool = PoolManager(PoolConfig("postgres", max_size=1, acquire_timeout_seconds=0))
    first = pool.acquire()
    with pytest.raises(PoolExhaustedError) as exc:
        pool.acquire(timeout_seconds=0)
    assert exc.value.code == "pool_exhausted"
    first.release()


def test_fail_closed_and_fail_open_modes_are_explicit():
    closed = PoolManager(PoolConfig("qdrant", fail_mode="fail_closed"))
    closed.set_reachable(False, error="network_down")
    with pytest.raises(PoolUnavailableError):
        closed.acquire(timeout_seconds=0)
    assert closed.health().degraded is True

    opened = PoolManager(PoolConfig("redis", fail_mode="fail_open"))
    opened.set_reachable(False, error="network_down")
    fallback = opened.acquire(timeout_seconds=0)
    assert fallback.fallback and fallback.degraded
    assert opened.health().last_error == "network_down"


def test_health_metadata_redacts_endpoint():
    pool = PoolManager(PoolConfig("postgres", endpoint="postgresql://user:secret@db/app"))
    assert "secret" not in str(pool.health().to_dict())
    assert "secret" not in str(pool.config.to_dict())
