"""Redis cache with an in-process L1 fallback.

Design goals
------------
1. Redis is an optimization, never a hard dependency: if Redis is down the API
   keeps serving and falls back to the process-local cache.
2. A transient outage must not disable caching forever. The client reconnects
   with a throttle instead of latching a permanent failure flag.
3. Keys are namespaced and versioned so several apps can share one Redis.
4. Observability is part of the feature: hit/miss counters, latency, memory and
   the last connection error are exposed through /data-sources/status.

The flow is cache-aside:
    read  -> memory -> Redis -> caller (loads data) -> write memory + Redis
    write -> memory + Redis with a TTL

Memory is checked first because it is a nanosecond-scale lookup. Redis is the
shared L2 so multiple uvicorn workers see the same cache.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urlsplit, urlunsplit

import redis as sync_redis

from fund_agent.config import settings

logger = logging.getLogger(__name__)


class JSONEncoder(json.JSONEncoder):
    """JSON encoder that keeps date/datetime values readable in Redis."""

    def default(self, obj):
        if isinstance(obj, datetime):
            return obj.isoformat()
        if isinstance(obj, date):
            return obj.isoformat()
        return super().default(obj)


def json_dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, cls=JSONEncoder)


class CacheManager:
    """Cache-aside manager: process memory (L1) + Redis (L2)."""

    # Compare-and-delete: only the owner of the token may release the lock.
    # A plain DEL could delete a lock that expired and was re-acquired by another
    # worker while the first worker was still finishing its request.
    RELEASE_LOCK_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
else
    return 0
end
"""

    def __init__(self) -> None:
        self._enabled = settings.CACHE_ENABLED
        self._ttl = settings.CACHE_TTL
        self._url = settings.REDIS_URL
        self._prefix = (settings.CACHE_KEY_PREFIX or "aresearch:v1").strip(":")
        self._retry_seconds = max(1, settings.CACHE_RECONNECT_SECONDS)
        self._jitter = min(max(settings.CACHE_TTL_JITTER, 0.0), 0.5)
        self._client: Optional[sync_redis.Redis] = None
        self._connected = False
        self._last_error: Optional[str] = None
        self._last_attempt = 0.0
        self._last_error_log = 0.0
        self._lock = threading.RLock()
        self._memory: dict[str, tuple[float, Any]] = {}
        self._stats = {
            "hits": 0,
            "memory_hits": 0,
            "redis_hits": 0,
            "misses": 0,
            "sets": 0,
            "errors": 0,
            "reconnects": 0,
            "lock_acquired": 0,
            "lock_busy": 0,
            "lock_unavailable": 0,
            "lock_wait_timeout": 0,
            "lock_released": 0,
        }

    # ------------------------------------------------------------------ setup

    async def init(self) -> None:
        """Connect eagerly at startup; failure is logged but never fatal."""
        if not self._enabled:
            logger.info("Cache disabled by CACHE_ENABLED=false; Redis is not used")
            return
        # redis-py is blocking; keep the event loop free during startup.
        if await asyncio.to_thread(self._connect):
            return
        logger.warning(
            "Redis unavailable at startup (%s); serving from process memory, "
            "will retry every %ss",
            self._last_error,
            self._retry_seconds,
        )

    async def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
            self._connected = False
        if client is not None:
            try:
                client.close()
            except Exception:  # pragma: no cover - best effort
                logger.debug("Redis close failed", exc_info=True)
        logger.info("Cache closed")

    def _connect(self) -> bool:
        """Create and validate a client, throttled by CACHE_RECONNECT_SECONDS."""
        if not self._enabled:
            return False
        with self._lock:
            if self._connected and self._client is not None:
                return True
            now = time.monotonic()
            if self._last_attempt and now - self._last_attempt < self._retry_seconds:
                return False
            self._last_attempt = now
            client = None
            try:
                client = sync_redis.from_url(
                    self._url,
                    decode_responses=True,
                    encoding="utf-8",
                    socket_connect_timeout=settings.REDIS_CONNECT_TIMEOUT,
                    socket_timeout=settings.REDIS_SOCKET_TIMEOUT,
                    health_check_interval=30,
                    max_connections=settings.REDIS_MAX_CONNECTIONS,
                )
                client.ping()
            except Exception as exc:
                if client is not None:
                    try:
                        client.close()
                    except Exception:  # pragma: no cover
                        pass
                self._connected = False
                self._last_error = f"{type(exc).__name__}: {exc}"
                self._stats["errors"] += 1
                logger.debug("Redis connect failed: %s", self._last_error)
                return False
            self._client = client
            self._connected = True
            self._last_error = None
            self._stats["reconnects"] += 1
            logger.info("Redis connected: %s", self._safe_url())
            return True

    def _mark_broken(self, exc: Exception) -> None:
        with self._lock:
            self._connected = False
            self._last_error = f"{type(exc).__name__}: {exc}"
            self._stats["errors"] += 1
            client, self._client = self._client, None
            now = time.monotonic()
            should_log = now - self._last_error_log > 60
            if should_log:
                self._last_error_log = now
        if client is not None:
            try:
                client.close()
            except Exception:  # pragma: no cover
                pass
        if should_log:
            logger.warning("Redis operation failed, falling back to memory: %s", self._last_error)

    # ------------------------------------------------------------------ memory

    def _memory_get(self, key: str) -> Optional[Any]:
        item = self._memory.get(key)
        if item is None:
            return None
        expires_at, value = item
        if expires_at <= time.monotonic():
            self._memory.pop(key, None)
            return None
        return json.loads(json_dumps(value))

    def _memory_set(self, key: str, value: Any, ttl: int) -> None:
        # Bound the L1 cache so a long-running process cannot leak memory.
        if len(self._memory) > 2048:
            now = time.monotonic()
            self._memory = {k: v for k, v in self._memory.items() if v[0] > now}
            if len(self._memory) > 2048:
                soonest = sorted(self._memory.items(), key=lambda item: item[1][0])[:512]
                for stale_key, _ in soonest:
                    self._memory.pop(stale_key, None)
        self._memory[key] = (time.monotonic() + ttl, json.loads(json_dumps(value)))

    # ------------------------------------------------------------------ ttl

    def _effective_ttl(self, ttl: Optional[int]) -> int:
        """Add small jitter so keys written together do not expire together."""
        base = int(ttl or self._ttl)
        if self._jitter <= 0:
            return max(1, base)
        spread = max(1, int(base * self._jitter))
        return max(1, base + random.randint(0, spread))

    # ------------------------------------------------------------------ reads

    def get_sync(self, key: str) -> Optional[Any]:
        """L1 -> L2 lookup. Returns None on a miss or any Redis failure."""
        if not self._enabled:
            return None
        memory_value = self._memory_get(key)
        if memory_value is not None:
            with self._lock:
                self._stats["hits"] += 1
                self._stats["memory_hits"] += 1
            return memory_value

        if self._connect():
            client = self._client
            if client is None:
                with self._lock:
                    self._stats["misses"] += 1
                return None
            try:
                raw = client.get(key)
            except Exception as exc:
                self._mark_broken(exc)
            else:
                if raw is not None:
                    try:
                        value = json.loads(raw)
                    except (TypeError, ValueError):
                        self._stats["errors"] += 1
                        logger.warning("Discarding invalid JSON in cache key %s", key)
                    else:
                        with self._lock:
                            self._stats["hits"] += 1
                            self._stats["redis_hits"] += 1
                        return value
        with self._lock:
            self._stats["misses"] += 1
        return None

    # ------------------------------------------------------------------ writes

    def set_sync(self, key: str, value: Any, ttl: Optional[int] = None) -> bool:
        """Write L1 + L2. L1 write succeeds even when Redis is unavailable."""
        if not self._enabled:
            return False
        effective_ttl = self._effective_ttl(ttl)
        self._memory_set(key, value, effective_ttl)
        stored = False
        if self._connect() and self._client is not None:
            try:
                self._client.set(key, json_dumps(value), ex=effective_ttl)
                stored = True
            except Exception as exc:
                self._mark_broken(exc)
        with self._lock:
            self._stats["sets"] += 1
        # L1 is the availability guarantee; Redis success is reported separately
        # through stats (redis_hits / errors), never by failing the caller.
        return stored or self._enabled

    def delete_sync(self, key: str) -> bool:
        if not self._enabled:
            return False
        self._memory.pop(key, None)
        deleted = False
        if self._connect() and self._client is not None:
            try:
                deleted = bool(self._client.delete(key))
            except Exception as exc:
                self._mark_broken(exc)
        return deleted

    # ------------------------------------------------------------------ locks

    def lock_key(self, cache_key: str) -> str:
        """Derive the lock key from the data key, keeping the same namespace."""
        marker = f"{self._prefix}:"
        suffix = cache_key[len(marker):] if cache_key.startswith(marker) else cache_key
        return f"{self._prefix}:lock:{suffix}"

    def acquire_lock(self, cache_key: str, ttl: Optional[int] = None) -> tuple[str, Optional[str]]:
        """Try to acquire a Redis lock with SET NX EX.

        Returns:
            ("acquired", token)     lock belongs to this caller
            ("busy", None)          another worker holds it
            ("unavailable", None)   Redis is down, callers should fall back to
                                    loading without coordination
        """
        if not self._enabled:
            return "unavailable", None
        ttl = max(1, int(ttl or settings.CACHE_LOCK_TTL))
        if not self._connect() or self._client is None:
            with self._lock:
                self._stats["lock_unavailable"] += 1
            return "unavailable", None
        token = uuid.uuid4().hex
        try:
            acquired = self._client.set(self.lock_key(cache_key), token, nx=True, ex=ttl)
        except Exception as exc:
            self._mark_broken(exc)
            with self._lock:
                self._stats["lock_unavailable"] += 1
            return "unavailable", None
        if acquired:
            with self._lock:
                self._stats["lock_acquired"] += 1
            return "acquired", token
        with self._lock:
            self._stats["lock_busy"] += 1
        return "busy", None

    def release_lock(self, cache_key: str, token: Optional[str]) -> bool:
        """Release only if we still own the token (atomic compare-and-delete)."""
        if not token or not self._connect() or self._client is None:
            return False
        try:
            released = bool(
                self._client.eval(
                    self.RELEASE_LOCK_SCRIPT,
                    1,
                    self.lock_key(cache_key),
                    token,
                )
            )
        except Exception as exc:
            self._mark_broken(exc)
            return False
        if released:
            with self._lock:
                self._stats["lock_released"] += 1
        return released

    def lock_ttl(self, cache_key: str) -> int:
        """Remaining TTL of a lock: -2 means it no longer exists."""
        if not self._connect() or self._client is None:
            return -2
        try:
            return int(self._client.ttl(self.lock_key(cache_key)))
        except Exception as exc:
            self._mark_broken(exc)
            return -2

    async def get_or_load(
        self,
        cache_key: str,
        ttl: int,
        loader: Callable[[], Awaitable[Any]],
        *,
        force: bool = False,
        lock_ttl: Optional[int] = None,
        wait_seconds: Optional[float] = None,
        poll_seconds: Optional[float] = None,
    ) -> tuple[Any, str]:
        """Single-flight cache-aside read.

        Only one worker builds a missing value. Other workers poll the cache
        while the Redis lock exists, then read the value the winner wrote.

        Returns ``(value, source)`` where source is ``"cache"`` or ``"built"``.
        """
        if not force:
            cached = await asyncio.to_thread(self.get_sync, cache_key)
            if cached is not None:
                return cached, "cache"

        lock_ttl = max(1, int(lock_ttl or settings.CACHE_LOCK_TTL))
        wait_seconds = (
            settings.CACHE_LOCK_WAIT_SECONDS if wait_seconds is None else max(0.0, wait_seconds)
        )
        poll_seconds = max(
            0.05,
            settings.CACHE_LOCK_POLL_SECONDS if poll_seconds is None else poll_seconds,
        )

        status, token = await asyncio.to_thread(self.acquire_lock, cache_key, lock_ttl)

        if status == "busy":
            cached = await self._wait_for_cache(cache_key, wait_seconds, poll_seconds)
            if cached is not None:
                return cached, "cache"
            # The holder crashed or exceeded the lock TTL. Try to take over.
            status, token = await asyncio.to_thread(self.acquire_lock, cache_key, lock_ttl)
            if status != "acquired":
                # Last resort: do not keep the HTTP request hanging. Duplicate
                # work is preferable to a timeout, and the cache is still written.
                value = await loader()
                await asyncio.to_thread(self.set_sync, cache_key, value, ttl)
                return value, "built"

        if status == "unavailable":
            # Redis is down: no cross-process coordination is possible. Keep the
            # request working and populate the local L1 cache.
            value = await loader()
            await asyncio.to_thread(self.set_sync, cache_key, value, ttl)
            return value, "built"

        try:
            if not force:
                # Double-check: another worker may have finished while we were
                # acquiring the lock.
                cached = await asyncio.to_thread(self.get_sync, cache_key)
                if cached is not None:
                    return cached, "cache"
            value = await loader()
            await asyncio.to_thread(self.set_sync, cache_key, value, ttl)
            return value, "built"
        finally:
            await asyncio.to_thread(self.release_lock, cache_key, token)

    async def _wait_for_cache(
        self,
        cache_key: str,
        wait_seconds: float,
        poll_seconds: float,
    ) -> Optional[Any]:
        """Poll L1/L2 while another worker builds; stop early if the lock is gone."""
        deadline = time.monotonic() + wait_seconds
        delay = poll_seconds
        while time.monotonic() < deadline:
            await asyncio.sleep(delay)
            cached = await asyncio.to_thread(self.get_sync, cache_key)
            if cached is not None:
                return cached
            if await asyncio.to_thread(self.lock_ttl, cache_key) == -2:
                return None
            # Back off up to 1s: many waiters should not hammer Redis.
            delay = min(1.0, delay * 1.5)
        with self._lock:
            self._stats["lock_wait_timeout"] += 1
        return None

    # ------------------------------------------------------------------ status

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def local_enabled(self) -> bool:
        return self._enabled

    @property
    def redis_connected(self) -> bool:
        return self._connected

    @property
    def mode(self) -> str:
        if not self._enabled:
            return "off"
        return "redis" if self._connected else "memory"

    @property
    def key_prefix(self) -> str:
        return self._prefix

    def _safe_url(self) -> str:
        """Never leak a Redis password into logs or the status API."""
        parts = urlsplit(self._url)
        netloc = parts.netloc
        if "@" in netloc:
            credentials, host = netloc.rsplit("@", 1)
            user = credentials.split(":", 1)[0]
            netloc = f"{user}:***@{host}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))

    def stats(self, include_redis: bool = True) -> dict:
        """Counters + (optionally) live Redis INFO; safe to call when down."""
        if include_redis and self._enabled and not self._connected:
            # The status page is also a natural reconnect probe; _connect() is throttled.
            self._connect()
        with self._lock:
            counters = dict(self._stats)
        total = counters["hits"] + counters["misses"]
        result = {
            "mode": self.mode,
            "enabled": self._enabled,
            "key_prefix": self._prefix,
            "ttl_jitter": self._jitter,
            "retry_seconds": self._retry_seconds,
            "connected": self._connected,
            "url": self._safe_url(),
            "last_error": self._last_error,
            "hits": counters["hits"],
            "memory_hits": counters["memory_hits"],
            "redis_hits": counters["redis_hits"],
            "misses": counters["misses"],
            "sets": counters["sets"],
            "errors": counters["errors"],
            "reconnects": counters["reconnects"],
            "lock_acquired": counters["lock_acquired"],
            "lock_busy": counters["lock_busy"],
            "lock_unavailable": counters["lock_unavailable"],
            "lock_wait_timeout": counters["lock_wait_timeout"],
            "lock_released": counters["lock_released"],
            "hit_rate_pct": round(counters["hits"] / total * 100, 1) if total else None,
        }
        if include_redis and self._connected and self._client is not None:
            try:
                started = time.perf_counter()
                self._client.ping()
                latency_ms = (time.perf_counter() - started) * 1000
                info = self._client.info()
                result["redis"] = {
                    "version": info.get("redis_version"),
                    "used_memory_human": info.get("used_memory_human"),
                    "connected_clients": info.get("connected_clients"),
                    "keys": self._client.dbsize(),
                    "latency_ms": round(latency_ms, 2),
                }
            except Exception as exc:
                self._mark_broken(exc)
                result["connected"] = False
                result["mode"] = "memory"
                result["last_error"] = self._last_error
        return result

    # ------------------------------------------------------------------ keys

    @staticmethod
    def make_key(prefix: str, *args: Any) -> str:
        """Build a namespaced key; empty/None parts are skipped, 0 is kept."""
        parts = [settings.CACHE_KEY_PREFIX.strip(":") or "aresearch:v1", str(prefix)]
        parts.extend(str(arg) for arg in args if arg is not None and str(arg) != "")
        key = ":".join(parts)
        # Keep keys readable but bounded for long argument lists.
        return re.sub(r"\s+", "_", key)


# Global cache manager used by the API and data-source wrappers.
cache = CacheManager()
