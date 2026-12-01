from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from services.common.cache import CacheClient
from services.common.database import check_db_ready, get_db
from services.common.schemas.common import HealthResponse, ReadyResponse
from services.common.schemas.idea_run import MetricsResponse
from services.gateway.services.run_service import RunService

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="gateway")


@router.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    db_ok = check_db_ready()
    redis_ok = CacheClient().ping()
    if not db_ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "not_ready", "checks": {"database": db_ok, "redis": redis_ok}},
        )
    return ReadyResponse(
        status="ready",
        service="gateway",
        checks={"database": db_ok, "redis": redis_ok},
    )


@router.get("/metrics", response_model=MetricsResponse)
def metrics(db: Annotated[Session, Depends(get_db)]) -> MetricsResponse:
    return RunService(db).get_metrics()
