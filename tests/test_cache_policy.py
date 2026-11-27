import fund_agent.cache as cache_module
from fund_agent.cache import CacheManager
from fund_agent.cache_policy import policy


def test_cache_policy_matches_data_refresh_frequency():
    assert policy("snapshot").ttl_seconds == 20
    assert policy("history").ttl_seconds == 6 * 60 * 60
    assert policy("financials").ttl_seconds == 24 * 60 * 60
    assert policy("special").ttl_seconds == 5 * 60


def test_cache_falls_back_to_process_memory_without_redis(monkeypatch):
    def unavailable(*args, **kwargs):
        raise ConnectionError("redis is not running in tests")

    monkeypatch.setattr(cache_module.sync_redis, "from_url", unavailable)
    cache = CacheManager()
    assert cache.set_sync("test:key", {"value": 1}, ttl=60)
    assert cache.get_sync("test:key") == {"value": 1}
    assert cache.delete_sync("test:key") is False
    assert cache.get_sync("test:key") is None
    assert cache.mode == "memory"
