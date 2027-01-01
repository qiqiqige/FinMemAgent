from backend.app.infra.fault_injection import (
    FaultInjectionError,
    FaultInjector,
    FaultSpec,
    classify_backend_failure,
)


def test_fault_injection_is_disabled_by_default_and_finite_when_enabled():
    disabled = FaultInjector(enabled=False)
    disabled.add(FaultSpec("redis", "get", remaining_calls=1))
    assert not disabled.apply("redis", "get").injected

    injector = FaultInjector(enabled=True, sleeper=lambda _: None)
    injector.add(FaultSpec("qdrant", "search", error_code="timeout", remaining_calls=2, latency_ms=3, metadata={"url": "http://secret"}))
    first = injector.apply("qdrant", "search", request_id="req-1")
    second = injector.apply("qdrant", "search", request_id="req-2")
    third = injector.apply("qdrant", "search", request_id="req-3")
    assert first.injected and second.injected and not third.injected
    assert first.retryable and first.latency_ms == 3
    assert first.metadata["url"] == "[redacted]"


def test_scope_and_backend_operation_matching():
    injector = FaultInjector(enabled=True)
    injector.add(FaultSpec("postgres", "write", error_code="connection_reset", scope="ws-a"))
    assert not injector.apply("postgres", "write", scope="ws-b").injected
    result = injector.apply("postgres", "write", scope="ws-a")
    assert result.injected and result.fail_mode == "fail_closed"


def test_raise_and_recovery_after_fault_count():
    injector = FaultInjector(enabled=True)
    injector.add(FaultSpec("redis", "get", remaining_calls=1))
    result = injector.apply("redis", "get")
    try:
        injector.raise_if_injected(result)
    except FaultInjectionError as exc:
        assert exc.result.error_code == "upstream_unavailable"
    else:
        raise AssertionError("expected injected fault")
    assert not injector.apply("redis", "get").injected


def test_backend_failure_classification():
    assert classify_backend_failure("redis", "read").fail_mode == "fail_open"
    assert classify_backend_failure("redis", "set").fail_mode == "fail_closed"
    assert classify_backend_failure("postgres", "query", error_code="timeout").retryable
