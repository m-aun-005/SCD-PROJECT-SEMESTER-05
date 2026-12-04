"""Shared /ready behaviour: Kubernetes readiness probes only look at the HTTP status code,
so a service that cannot serve must answer 503, not 200 with "not_ready" in the body."""

from fastapi import HTTPException, status

from services.common.schemas.common import ReadyResponse


def ready_or_503(service: str, checks: dict[str, bool], *, ok: bool | None = None) -> ReadyResponse:
    """Return 200 when ready (``ok`` defaults to all checks passing), else raise 503."""
    is_ready = all(checks.values()) if ok is None else ok
    if not is_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "not_ready", "service": service, "checks": checks},
        )
    return ReadyResponse(status="ready", service=service, checks=checks)
