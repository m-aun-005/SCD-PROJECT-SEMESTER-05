"""M5 as the exit for hosted-model calls, so that only M5 needs internet access.

Agent containers set ``LLM_BASE_URL=http://tools:8003/llm``. M5 forwards the request to the one
upstream configured on M5 (``LLM_UPSTREAM_BASE_URL``): callers cannot choose the destination.
"""

from typing import Any

import httpx
from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, Response

from services.common.config import get_settings

router = APIRouter()

_FORWARDED_HEADERS = ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens")
_http_client: httpx.Client | None = None  # tests inject a mock transport


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"message": message}})


@router.post("/llm/chat/completions")
def chat_completions(
    request: Request, payload: dict[str, Any] = Body(...)  # noqa: B008
) -> Response:
    settings = get_settings()
    upstream = settings.llm_upstream_base_url.rstrip("/")
    if not upstream:
        return _error(503, "LLM_UPSTREAM_BASE_URL is not configured on M5")
    authorization = request.headers.get("authorization", "")
    if not authorization:
        return _error(401, "Missing Authorization header")

    client = _http_client or httpx.Client(timeout=float(settings.llm_timeout_seconds))
    try:
        resp = client.post(
            f"{upstream}/chat/completions",
            json=payload,
            headers={"Authorization": authorization, "Content-Type": "application/json"},
        )
    except httpx.HTTPError as exc:
        return _error(502, f"Upstream model unreachable: {type(exc).__name__}")
    finally:
        if _http_client is None:
            client.close()
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type", "application/json"),
        headers={k: resp.headers[k] for k in _FORWARDED_HEADERS if k in resp.headers},
    )
