from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

from services.common.config import get_settings
from services.common.exceptions import register_exception_handlers
from services.common.logging import configure_logging
from services.common.schemas.common import HealthResponse, ReadyResponse
from services.tools.fetcher import ToolFetcher
from services.tools.llm_proxy import router as llm_router

settings = get_settings()
configure_logging(service_name="tools", level=settings.log_level)

app = FastAPI(
    title="M5 Tool Layer",
    version="0.1.0",
    description=(
        "Single controlled internet exit with allow-list, robots.txt, rate limits & sanitizer."
    ),
)
register_exception_handlers(app)

app.include_router(llm_router)

_fetcher = ToolFetcher()


class FetchRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    method: str = Field(default="GET", pattern="^(GET|POST)$")
    headers: dict[str, str] = Field(default_factory=dict)
    json_body: dict[str, Any] | None = None
    respect_robots: bool = True
    use_cache: bool = True
    # Per-run page budget (Guide §7): fetches for one run id stop at min(max_pages, server cap)
    run_id: str | None = Field(default=None, max_length=120)
    max_pages: int | None = Field(default=None, ge=1)


class FetchResponse(BaseModel):
    url: str
    domain: str
    status_code: int
    content_type: str
    raw_size: int
    clean_text: str
    json_data: Any | None = None
    cache_hit: bool
    injection_detected: bool
    stripped_patterns: list[str] = Field(default_factory=list)


def get_fetcher() -> ToolFetcher:
    return _fetcher


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="tools")


@app.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    return ReadyResponse(
        status="ready",
        service="tools",
        checks={"allow_list_loaded": bool(_fetcher.allowed_domains)},
    )


@app.post("/fetch", response_model=FetchResponse)
def post_fetch(payload: FetchRequest) -> FetchResponse:
    res = get_fetcher().fetch(
        payload.url,
        method=payload.method,
        headers=payload.headers,
        json_body=payload.json_body,
        respect_robots=payload.respect_robots,
        use_cache=payload.use_cache,
        run_id=payload.run_id,
        max_pages=payload.max_pages,
    )
    return FetchResponse(
        url=res.url,
        domain=res.domain,
        status_code=res.status_code,
        content_type=res.content_type,
        raw_size=res.raw_size,
        clean_text=res.clean_text,
        json_data=res.json_data,
        cache_hit=res.cache_hit,
        injection_detected=res.injection_detected,
        stripped_patterns=res.stripped_patterns,
    )
