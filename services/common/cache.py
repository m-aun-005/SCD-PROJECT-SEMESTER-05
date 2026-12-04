import hashlib
import json
import logging
import time
from typing import Any

import redis

from services.common.config import get_settings

logger = logging.getLogger(__name__)


def build_verdict_cache_key(
    *,
    idea_id: str,
    version: int,
    profile_version: int,
    rubric_version: str,
    config_version: str,
) -> str:
    """Build deterministic cache key that invalidates when profile, rubric, or config changes."""
    raw = f"{idea_id}:v{version}:p{profile_version}:r{rubric_version}:c{config_version}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"verdict:{idea_id}:v{version}:p{profile_version}:{rubric_version}:{digest}"


class CacheClient:
    """Thin Redis wrapper with safe fallback when Redis is unreachable in lightweight dev."""

    def __init__(self, redis_url: str | None = None, ttl_seconds: int | None = None) -> None:
        settings = get_settings()
        self._url = redis_url or settings.redis_url
        self._ttl = ttl_seconds or settings.cache_ttl_seconds
        self._client: redis.Redis | None = None
        self._down_until = 0.0
        self.hits = 0
        self.misses = 0

    def _mark_down(self, seconds: float = 30.0) -> None:
        """Circuit breaker: after a failure, skip Redis for a while instead of timing out."""
        self._down_until = time.monotonic() + seconds

    def _get_client(self) -> redis.Redis | None:
        if time.monotonic() < self._down_until:
            return None
        if self._client is None:
            try:
                self._client = redis.Redis.from_url(
                    self._url,
                    decode_responses=True,
                    socket_connect_timeout=0.5,
                    socket_timeout=0.5,
                )
            except Exception as exc:
                logger.warning("Redis client init failed: %s", exc)
                return None
        return self._client

    def ping(self) -> bool:
        client = self._get_client()
        if client is None:
            return False
        try:
            return bool(client.ping())
        except Exception:
            return False

    def get_json(self, key: str) -> tuple[dict[str, Any] | None, bool]:
        """Fetch cached JSON payload and return (payload, cache_hit)."""
        client = self._get_client()
        if client is None:
            self.misses += 1
            return None, False
        try:
            val = client.get(key)
            if val is None:
                self.misses += 1
                return None, False
            self.hits += 1
            return json.loads(str(val)), True
        except Exception as exc:
            logger.debug("Redis get skipped for %s: %s", key, exc)
            self._mark_down()
            self.misses += 1
            return None, False

    def set_json(self, key: str, payload: dict[str, Any], ttl: int | None = None) -> bool:
        client = self._get_client()
        if client is None:
            return False
        try:
            client.setex(key, ttl or self._ttl, json.dumps(payload, default=str))
            return True
        except Exception as exc:
            logger.debug("Redis set skipped for %s: %s", key, exc)
            self._mark_down()
            return False

    def incr_window(self, key: str, ttl_seconds: int) -> int | None:
        """Atomically increment a counter with expiry; None when Redis is unavailable."""
        client = self._get_client()
        if client is None:
            return None
        try:
            count = int(client.incr(key))  # type: ignore[arg-type]
            if count == 1:
                client.expire(key, ttl_seconds)
            return count
        except Exception as exc:
            logger.debug("Redis incr skipped for %s: %s", key, exc)
            self._mark_down()
            return None


_shared_cache: CacheClient | None = None


def get_cache_client() -> CacheClient:
    """Process-wide cache client so hit/miss counters survive across requests (/metrics)."""
    global _shared_cache
    if _shared_cache is None:
        _shared_cache = CacheClient()
    return _shared_cache


def reset_cache_client() -> None:
    global _shared_cache
    _shared_cache = None
