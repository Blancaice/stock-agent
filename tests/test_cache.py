import asyncio

import pytest

import fund_agent.cache as cache_module
from fund_agent.cache import CacheManager
from fund_agent.config import settings


class FakeRedis:
    """Minimal redis-py surface used by CacheManager."""

    def __init__(self, store: dict, down: bool = False):
        self.store = store
        self.ttls: dict = {}
        self.down = down
        self.closed = False
        self.fail_get = False
        self.closed_calls = 0
        self.last_ttl = None

    def ping(self):
        if self.down:
            raise ConnectionError("redis is down")
        return True

    def get(self, key):
        if self.fail_get:
            raise TimeoutError("socket timeout")
        return self.store.get(key)

    def set(self, key, value, ex=None, nx=False):
        if self.down:
            raise ConnectionError("redis is down")
        if nx and key in self.store:
            return None
        self.store[key] = value
        self.ttls[key] = ex
        self.last_ttl = ex
        return True

    def setex(self, key, ttl, value):
        return self.set(key, value, ex=ttl)

    def ttl(self, key):
        if key not in self.store:
            return -2
        return self.ttls.get(key) or -1

    def eval(self, script, numkeys, *keys_and_args):
        key, token = keys_and_args
        if self.store.get(key) == token:
            self.store.pop(key, None)
            self.ttls.pop(key, None)
            return 1
        return 0

    def delete(self, key):
        self.ttls.pop(key, None)
        return 1 if self.store.pop(key, None) is not None else 0

    def close(self):
        self.closed = True
        self.closed_calls += 1

    def info(self):
        return {"redis_version": "7.2.0", "used_memory_human": "1.2M", "connected_clients": 2}

    def dbsize(self):
        return len(self.store)


@pytest.fixture
def fake_redis(monkeypatch):
    store: dict = {}
    state = {"down": True, "fail_get": False}
    clients: list[FakeRedis] = []

    def factory(*args, **kwargs):
        client = FakeRedis(store, down=state["down"])
        client.fail_get = state["fail_get"]
        clients.append(client)
        return client

    monkeypatch.setattr(cache_module.sync_redis, "from_url", factory)
    return {"store": store, "state": state, "clients": clients}


def make_manager(**overrides) -> CacheManager:
    manager = CacheManager()
    manager._enabled = True
    manager._jitter = 0
    manager._retry_seconds = 10
    for key, value in overrides.items():
        setattr(manager, key, value)
    return manager


def test_memory_fallback_keeps_serving_when_redis_is_down(fake_redis):
    manager = make_manager()
    assert asyncio.run(manager.init()) is None
    assert manager.redis_connected is False
    assert manager.mode == "memory"

    assert manager.set_sync("k1", {"value": 1}, 60) is True
    assert manager.get_sync("k1") == {"value": 1}
    stats = manager.stats(include_redis=False)
    assert stats["memory_hits"] == 1
    assert stats["errors"] >= 1
    assert stats["connected"] is False


def test_reconnects_after_outage_instead_of_latching_failure(fake_redis):
    manager = make_manager()
    manager.set_sync("k1", {"value": 1}, 60)
    assert manager.redis_connected is False

    fake_redis["state"]["down"] = False
    manager._last_attempt = 0  # bypass the reconnect throttle in the test
    manager._memory.clear()
    assert manager.set_sync("k2", {"value": 2}, 60) is True
    assert manager.redis_connected is True
    assert fake_redis["store"], "setex should reach Redis after reconnect"

    manager._memory.clear()
    assert manager.get_sync("k2") == {"value": 2}
    stats = manager.stats(include_redis=False)
    assert stats["redis_hits"] == 1
    assert stats["reconnects"] == 1


def test_operation_failure_marks_broken_and_falls_back(fake_redis):
    fake_redis["state"]["down"] = False
    manager = make_manager()
    manager._connect()
    assert manager.redis_connected is True

    fake_redis["state"]["fail_get"] = True
    manager._client.fail_get = True
    assert manager.get_sync("missing") is None
    assert manager.redis_connected is False
    assert manager.mode == "memory"
    assert "TimeoutError" in (manager._last_error or "")

    manager.set_sync("k3", {"value": 3}, 30)
    assert manager.get_sync("k3") == {"value": 3}


def test_disable_cache_returns_off_without_touching_redis(fake_redis):
    manager = make_manager(_enabled=False)
    assert manager.set_sync("k", {"value": 1}) is False
    assert manager.get_sync("k") is None
    assert manager.mode == "off"
    assert not fake_redis["clients"]


def test_key_namespace_is_versioned_and_keeps_zero():
    key = CacheManager.make_key("a-share", "history", "600519.SH", 0)
    assert key == f"{settings.CACHE_KEY_PREFIX}:a-share:history:600519.SH:0"
    assert key.startswith("aresearch:v1:")


def test_status_masks_redis_password():
    manager = make_manager(_url="redis://app:super-secret@redis.internal:6379/0")
    safe = manager._safe_url()
    assert "super-secret" not in safe
    assert "app:***@" in safe


def test_ttl_jitter_stays_within_bounds():
    manager = make_manager(_jitter=0.2)
    for _ in range(20):
        ttl = manager._effective_ttl(100)
        assert 100 <= ttl <= 120


def test_stats_exposes_hit_rate_and_redis_info(fake_redis):
    fake_redis["state"]["down"] = False
    manager = make_manager()
    manager.set_sync("hit", {"value": 1}, 60)
    manager.get_sync("hit")
    manager.get_sync("miss")
    stats = manager.stats()
    assert stats["hits"] == 1
    assert stats["misses"] == 1
    assert stats["hit_rate_pct"] == 50.0
    assert stats["redis"]["version"] == "7.2.0"
    assert stats["redis"]["keys"] >= 1
    assert stats["mode"] == "redis"


def test_status_call_also_probes_reconnect(fake_redis):
    manager = make_manager()
    manager.set_sync("k", {"value": 1}, 60)
    assert manager.mode == "memory"

    fake_redis["state"]["down"] = False
    manager._last_attempt = 0
    stats = manager.stats()
    assert stats["mode"] == "redis"
    assert stats["connected"] is True
    assert stats["last_error"] is None


def test_lock_is_exclusive_and_release_requires_owner(fake_redis):
    fake_redis["state"]["down"] = False
    manager = make_manager()
    key = "aresearch:v1:a-share:overview:2026-11-15"

    status, token = manager.acquire_lock(key, ttl=30)
    assert status == "acquired"
    assert token

    status, other = manager.acquire_lock(key, ttl=30)
    assert status == "busy"
    assert other is None

    assert manager.release_lock(key, "not-the-owner") is False
    assert manager.lock_ttl(key) == 30
    assert manager.release_lock(key, token) is True
    assert manager.lock_ttl(key) == -2

    status, second = manager.acquire_lock(key, ttl=30)
    assert status == "acquired"
    assert second != token


def test_lock_key_stays_inside_namespace():
    manager = make_manager()
    assert (
        manager.lock_key("aresearch:v1:a-share:overview:2026-11-15")
        == "aresearch:v1:lock:a-share:overview:2026-11-15"
    )


def test_lock_unavailable_does_not_block_request(fake_redis):
    manager = make_manager()
    status, token = manager.acquire_lock("k", ttl=30)
    assert status == "unavailable"
    assert token is None

    calls = 0

    async def scenario():
        async def loader():
            nonlocal calls
            calls += 1
            return {"value": 1}

        return await manager.get_or_load("aresearch:v1:k", 60, loader, wait_seconds=0.1)

    value, source = asyncio.run(scenario())
    assert value == {"value": 1}
    assert source == "built"
    assert calls == 1
    assert manager.get_sync("aresearch:v1:k") == {"value": 1}
    assert manager.stats(include_redis=False)["lock_unavailable"] >= 1


def test_single_flight_collapses_three_concurrent_loaders(fake_redis):
    fake_redis["state"]["down"] = False
    manager = make_manager()
    calls = 0

    async def scenario():
        async def loader():
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.15)
            return {"value": calls}

        return await asyncio.gather(
            manager.get_or_load("aresearch:v1:data:x", 60, loader, wait_seconds=2, poll_seconds=0.05),
            manager.get_or_load("aresearch:v1:data:x", 60, loader, wait_seconds=2, poll_seconds=0.05),
            manager.get_or_load("aresearch:v1:data:x", 60, loader, wait_seconds=2, poll_seconds=0.05),
        )

    results = asyncio.run(scenario())
    assert calls == 1, "only the lock owner may load"
    assert all(value == {"value": 1} for value, _ in results)
    assert any(source == "cache" for _, source in results)
    stats = manager.stats(include_redis=False)
    assert stats["lock_acquired"] == 1
    assert stats["lock_busy"] >= 1
    assert stats["lock_released"] == 1
