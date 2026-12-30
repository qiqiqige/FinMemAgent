from backend.app.infra.cache import RedisEvidenceCache
from backend.app.observability.telemetry import TelemetryManager
from backend.app.settings import Settings


def test_redis_cache_disabled_is_explicit():
    cache = RedisEvidenceCache()
    assert cache.enabled is False
    assert cache.get_json('missing') is None
    assert cache.health()['status'] == 'disabled'


def test_telemetry_disabled_is_explicit():
    manager = TelemetryManager()
    assert manager.health()['backend'] == 'disabled'
    manager.record_event({'stage': 'test', 'token_used': 1})


def test_infrastructure_settings_include_persistence_endpoints():
    settings = Settings()
    assert settings.qdrant_collection == 'financial_evidence'
