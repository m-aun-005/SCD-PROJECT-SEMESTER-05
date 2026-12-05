import hashlib
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from services.common.config import get_settings
from services.common.exceptions import (
    AppError,
    BudgetExceededError,
    ExternalServiceError,
    ForbiddenError,
)
from services.tools.sanitizer import sanitize_external_text

DEFAULT_ALLOWED_DOMAINS: tuple[str, ...] = (
    "hacker-news.firebaseio.com",
    "hn.algolia.com",
    "api.github.com",
    "oauth.reddit.com",
    "www.reddit.com",
    "api.producthunt.com",
    "yc-oss.github.io",
)

USER_AGENT = "IdeaValidatorBot/0.1 (CS4032-Academic-Project; +https://github.com)"


@dataclass
class FetchResult:
    url: str
    domain: str
    status_code: int
    content_type: str
    raw_size: int
    clean_text: str
    json_data: Any | None
    cache_hit: bool
    injection_detected: bool
    stripped_patterns: list[str]


def _sanitize_json_value(val: Any, detected: list[str]) -> Any:
    if isinstance(val, str):
        res = sanitize_external_text(val)
        if res.injection_detected:
            detected.extend(res.stripped_patterns)
        return res.clean_text
    if isinstance(val, list):
        return [_sanitize_json_value(item, detected) for item in val]
    if isinstance(val, dict):
        return {k: _sanitize_json_value(v, detected) for k, v in val.items()}
    return val


class ToolFetcher:
    """Controlled internet gateway enforcing allow-list, robots.txt, rate limits, cache, retries."""

    def __init__(
        self,
        *,
        allowed_domains: tuple[str, ...] = DEFAULT_ALLOWED_DOMAINS,
        requests_per_minute_per_domain: int = 30,
        cache_ttl_seconds: int = 600,
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.allowed_domains = {d.lower() for d in allowed_domains}
        self.rpm = requests_per_minute_per_domain
        self.cache_ttl = cache_ttl_seconds
        self.timeout = timeout_seconds
        self.max_retries = max_retries
        self._client = http_client

        self._rate_windows: dict[str, deque[float]] = defaultdict(deque)
        # Network fetches per run id: the tool-layer side of the run budget (Guide §7)
        self._pages_by_run: dict[str, int] = defaultdict(int)
        self._cache: dict[str, tuple[float, FetchResult]] = {}
        self._robots_cache: dict[str, RobotFileParser | None] = {}

    def _validate_url(self, url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise AppError(f"Unsupported URL scheme '{parsed.scheme}'")
        host = (parsed.hostname or "").lower()
        if not host:
            raise AppError("URL is missing hostname")
        if host not in self.allowed_domains:
            raise ForbiddenError(f"Domain '{host}' is not in M5 allow-list")
        return host

    def _charge_page(self, run_id: str | None, max_pages: int | None) -> None:
        """Count a network fetch against the run's page cap; cached answers cost nothing."""
        if not run_id:
            return
        cap = get_settings().max_pages_per_run
        if max_pages is not None:
            cap = min(cap, max_pages)
        if self._pages_by_run[run_id] >= cap:
            raise BudgetExceededError(
                f"Page budget reached for run '{run_id}' ({cap} pages); approval needed"
            )
        self._pages_by_run[run_id] += 1

    def _enforce_rate_limit(self, domain: str) -> None:
        now = time.monotonic()
        window = self._rate_windows[domain]
        while window and now - window[0] > 60.0:
            window.popleft()
        if len(window) >= self.rpm:
            raise AppError(
                f"Rate limit exceeded for domain '{domain}' ({self.rpm} req/min)",
                status_code=429,
                code="rate_limited",
            )
        window.append(now)

    def _check_robots(self, url: str, domain: str, client: httpx.Client) -> None:
        # Official JSON/GraphQL API endpoints don't use HTML crawling robots rules,
        # but we still respect robots.txt if present and readable.
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self._robots_cache:
            robots_url = f"{origin}/robots.txt"
            parser = RobotFileParser()
            parser.set_url(robots_url)
            try:
                resp = client.get(robots_url, headers={"User-Agent": USER_AGENT}, timeout=5.0)
                if resp.status_code == 200:
                    parser.parse(resp.text.splitlines())
                    self._robots_cache[origin] = parser
                else:
                    self._robots_cache[origin] = None
            except Exception:
                self._robots_cache[origin] = None

        cached_parser = self._robots_cache[origin]
        if cached_parser is not None and not cached_parser.can_fetch(USER_AGENT, url):
            raise ForbiddenError(f"Blocked by robots.txt on '{domain}'")

    def _cache_key(self, url: str, method: str, body_sig: str) -> str:
        raw = f"{method.upper()}:{url}:{body_sig}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def fetch(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        respect_robots: bool = True,
        use_cache: bool = True,
        run_id: str | None = None,
        max_pages: int | None = None,
    ) -> FetchResult:
        domain = self._validate_url(url)
        key = self._cache_key(url, method, str(json_body or ""))

        if use_cache and key in self._cache:
            ts, cached = self._cache[key]
            if time.monotonic() - ts < self.cache_ttl:
                return FetchResult(
                    url=cached.url,
                    domain=cached.domain,
                    status_code=cached.status_code,
                    content_type=cached.content_type,
                    raw_size=cached.raw_size,
                    clean_text=cached.clean_text,
                    json_data=cached.json_data,
                    cache_hit=True,
                    injection_detected=cached.injection_detected,
                    stripped_patterns=list(cached.stripped_patterns),
                )

        self._charge_page(run_id, max_pages)
        self._enforce_rate_limit(domain)

        req_headers = {"User-Agent": USER_AGENT, **(headers or {})}
        owns_client = self._client is None
        client = self._client or httpx.Client(timeout=self.timeout)
        try:
            if respect_robots and method.upper() == "GET":
                self._check_robots(url, domain, client)

            last_exc: Exception | None = None
            response: httpx.Response | None = None
            for attempt in range(self.max_retries + 1):
                try:
                    response = client.request(
                        method=method.upper(),
                        url=url,
                        headers=req_headers,
                        json=json_body,
                        timeout=self.timeout,
                    )
                    if (
                        response.status_code in {429, 500, 502, 503, 504}
                        and attempt < self.max_retries
                    ):
                        time.sleep(0.2 * (2**attempt))
                        continue
                    break
                except httpx.HTTPError as exc:
                    last_exc = exc
                    if attempt < self.max_retries:
                        time.sleep(0.2 * (2**attempt))
                    else:
                        raise ExternalServiceError(
                            f"M5 fetch failed for '{domain}': {exc}"
                        ) from exc

            if response is None:
                raise ExternalServiceError(f"M5 fetch failed for '{domain}': {last_exc}")

            if response.status_code >= 400:
                raise ExternalServiceError(
                    f"Upstream '{domain}' returned HTTP {response.status_code}"
                )

            content_type = response.headers.get("content-type", "")
            raw_text = response.text
            san = sanitize_external_text(raw_text)
            stripped = list(san.stripped_patterns)

            parsed_json: Any | None = None
            if "json" in content_type.lower() or raw_text.lstrip().startswith(("{", "[")):
                try:
                    raw_json = response.json()
                    parsed_json = _sanitize_json_value(raw_json, stripped)
                except ValueError:
                    parsed_json = None

            unique_patterns = sorted(set(stripped))
            result = FetchResult(
                url=url,
                domain=domain,
                status_code=response.status_code,
                content_type=content_type,
                raw_size=len(raw_text),
                clean_text=san.clean_text,
                json_data=parsed_json,
                cache_hit=False,
                injection_detected=bool(unique_patterns),
                stripped_patterns=unique_patterns,
            )
            if use_cache:
                self._cache[key] = (time.monotonic(), result)
            return result
        finally:
            if owns_client:
                client.close()
