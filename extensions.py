"""Redis and in-memory implementations for TTL caching and per-IP rate limiting."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import threading
import time
from typing import Any

import redis

logger = logging.getLogger("weather_api.extensions")


@dataclass
class _CacheEntry:
    value: Any
    expires_at: float


class InMemoryTTLCache:
    """Thread-safe in-memory cache with per-entry expiration (single-process dev/test)."""

    backend_name = "memory"

    def __init__(self, ttl_seconds: int = 300) -> None:
        self.ttl_seconds = ttl_seconds
        self._store: dict[str, _CacheEntry] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        if self.ttl_seconds <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            if now >= entry.expires_at:
                del self._store[key]
                return None
            return entry.value

    def set(self, key: str, value: Any) -> None:
        if self.ttl_seconds <= 0:
            return
        expires_at = time.monotonic() + self.ttl_seconds
        with self._lock:
            self._store[key] = _CacheEntry(value=value, expires_at=expires_at)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def ping(self) -> bool:
        return True


class RedisTTLCache:
    """Shared Redis TTL cache for multi-worker Gunicorn deployments."""

    backend_name = "redis"

    def __init__(
        self,
        redis_client: redis.Redis,
        ttl_seconds: int = 300,
        key_prefix: str = "weather:",
    ) -> None:
        self.client = redis_client
        self.ttl_seconds = ttl_seconds
        self.key_prefix = key_prefix

    def _prefixed(self, key: str) -> str:
        return f"{self.key_prefix}{key}"

    def get(self, key: str) -> Any | None:
        if self.ttl_seconds <= 0:
            return None
        try:
            raw = self.client.get(self._prefixed(key))
        except redis.RedisError as exc:
            logger.warning("Redis cache get failed: %s", exc)
            return None
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return None

    def set(self, key: str, value: Any) -> None:
        if self.ttl_seconds <= 0:
            return
        try:
            self.client.setex(self._prefixed(key), self.ttl_seconds, json.dumps(value))
        except redis.RedisError as exc:
            logger.warning("Redis cache set failed: %s", exc)

    def clear(self) -> None:
        try:
            keys = list(self.client.scan_iter(match=f"{self.key_prefix}*"))
            if keys:
                self.client.delete(*keys)
        except redis.RedisError as exc:
            logger.warning("Redis cache clear failed: %s", exc)

    def ping(self) -> bool:
        try:
            return bool(self.client.ping())
        except redis.RedisError:
            return False


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


class RateLimiter:
    """Fixed-window per-IP rate limiter backed by Redis or in-memory storage."""

    def __init__(
        self,
        limit_per_minute: int = 30,
        enabled: bool = True,
        redis_client: redis.Redis | None = None,
    ) -> None:
        self.limit_per_minute = max(1, limit_per_minute)
        self.enabled = enabled
        self.redis_client = redis_client
        self._lock = threading.Lock()
        self._windows: dict[str, tuple[int, int]] = {}

    def check(self, client_ip: str) -> RateLimitResult:
        if not self.enabled:
            return RateLimitResult(
                allowed=True,
                limit=self.limit_per_minute,
                remaining=self.limit_per_minute,
                retry_after=0,
            )

        now = int(time.time())
        window_id = now // 60
        retry_after = 60 - (now % 60)
        key = f"ratelimit:{client_ip}:{window_id}"

        if self.redis_client is not None:
            try:
                pipe = self.redis_client.pipeline()
                pipe.incr(key, 1)
                pipe.expire(key, 65)
                count, _ = pipe.execute()
                count_int = int(count)
                allowed = count_int <= self.limit_per_minute
                remaining = max(0, self.limit_per_minute - count_int)
                return RateLimitResult(
                    allowed=allowed,
                    limit=self.limit_per_minute,
                    remaining=remaining,
                    retry_after=0 if allowed else retry_after,
                )
            except redis.RedisError as exc:
                logger.warning("Redis rate limit failed, falling back to memory: %s", exc)

        with self._lock:
            # Prune expired windows for other keys lazily when storing
            current_window, count = self._windows.get(client_ip, (window_id, 0))
            if current_window != window_id:
                count = 0
            count += 1
            self._windows[client_ip] = (window_id, count)

        allowed = count <= self.limit_per_minute
        remaining = max(0, self.limit_per_minute - count)
        return RateLimitResult(
            allowed=allowed,
            limit=self.limit_per_minute,
            remaining=remaining,
            retry_after=0 if allowed else retry_after,
        )


def build_cache_and_limiter(
    cache_type: str,
    redis_url: str,
    ttl_seconds: int,
    rate_limit_enabled: bool,
    rate_limit_per_minute: int,
) -> tuple[InMemoryTTLCache | RedisTTLCache, RateLimiter]:
    """Build cache and rate limiter, using Redis when configured and reachable."""
    redis_client: redis.Redis | None = None
    if cache_type == "redis":
        candidate = redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=2)
        try:
            candidate.ping()
            redis_client = candidate
        except redis.RedisError as exc:
            logger.warning(
                "CACHE_TYPE=redis configured but Redis is unreachable (%s); falling back to memory.",
                exc,
            )

    cache: InMemoryTTLCache | RedisTTLCache = (
        RedisTTLCache(redis_client=redis_client, ttl_seconds=ttl_seconds)
        if redis_client is not None
        else InMemoryTTLCache(ttl_seconds=ttl_seconds)
    )
    limiter = RateLimiter(
        limit_per_minute=rate_limit_per_minute,
        enabled=rate_limit_enabled,
        redis_client=redis_client,
    )
    return cache, limiter
