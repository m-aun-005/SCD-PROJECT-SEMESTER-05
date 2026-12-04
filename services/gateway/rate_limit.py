"""Per-client rate limiting for the public API (M1 "rate limits").

Fixed one-minute windows keyed by the bearer token (or client IP when anonymous). Redis is used
when reachable so the limit holds across autoscaled gateway replicas; otherwise an in-process
counter is used (single replica / local dev).
"""

import hashlib
import threading
import time
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from services.common.cache import get_cache_client

EXEMPT_PATHS = frozenset({"/health", "/ready", "/metrics", "/docs", "/openapi.json"})


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, *, limit_per_minute: int) -> None:
        super().__init__(app)
        self.limit = limit_per_minute
        self._lock = threading.Lock()
        self._counts: dict[str, tuple[int, int]] = {}

    @staticmethod
    def _client_key(request: Request) -> str:
        auth = request.headers.get("authorization", "")
        if auth:
            return "tok:" + hashlib.sha256(auth.encode("utf-8")).hexdigest()[:20]
        host = request.client.host if request.client else "unknown"
        return f"ip:{host}"

    def _hit(self, key: str, window: int) -> int:
        shared = get_cache_client().incr_window(f"ratelimit:{key}:{window}", 65)
        if shared is not None:
            return shared
        with self._lock:  # Redis unavailable: local counter
            win, count = self._counts.get(key, (window, 0))
            count = count + 1 if win == window else 1
            self._counts[key] = (window, count)
            if len(self._counts) > 10_000:  # drop stale windows
                self._counts = {k: v for k, v in self._counts.items() if v[0] == window}
            return count

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if self.limit <= 0 or request.url.path in EXEMPT_PATHS or request.method == "OPTIONS":
            return await call_next(request)
        now = time.time()
        window = int(now // 60)
        count = self._hit(self._client_key(request), window)
        remaining = max(0, self.limit - count)
        if count > self.limit:
            retry_after = max(1, int(60 - (now % 60)))
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": "rate_limited",
                        "message": f"Rate limit of {self.limit} requests/minute exceeded.",
                    }
                },
                headers={"Retry-After": str(retry_after), "X-RateLimit-Limit": str(self.limit)},
            )
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(self.limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
