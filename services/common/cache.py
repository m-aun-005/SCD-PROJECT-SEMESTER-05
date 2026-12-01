import hashlib
import json
import logging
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
        self.hits = 0
        self.misses = 0

    def _get_client(self) -> redis.Redis | None:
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
            return False
