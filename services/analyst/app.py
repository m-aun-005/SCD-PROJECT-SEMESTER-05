from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Query
from sqlalchemy.orm import Session

from services.analyst.analyzer import analyze_niches, extract_gaps, list_niches
from services.common.config import get_settings
from services.common.database import check_db_ready, get_db
from services.common.exceptions import register_exception_handlers
from services.common.logging import configure_logging
from services.common.schemas.common import HealthResponse, ReadyResponse

settings = get_settings()
configure_logging(service_name="analyst", level=settings.log_level)

app = FastAPI(
    title="M7 Niche and Trend Analyst",
    version="0.1.0",
    description="Clusters idea cards into niches, monthly trends, and cited gaps.",
)
register_exception_handlers(app)
router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="analyst")


@router.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    db_ok = check_db_ready()
    return ReadyResponse(
        status="ready" if db_ok else "not_ready",
        service="analyst",
        checks={"database": db_ok},
    )


@router.post("/analyze")
def post_analyze(db: Annotated[Session, Depends(get_db)]) -> dict[str, object]:
    return analyze_niches(db)


@router.get("/niches")
def get_niches(db: Annotated[Session, Depends(get_db)]) -> list[dict[str, object]]:
    return [asdict(n) for n in list_niches(db)]


@router.get("/gaps")
def get_gaps(
    db: Annotated[Session, Depends(get_db)],
    niche: Annotated[str | None, Query()] = None,
) -> list[dict[str, object]]:
    return [asdict(g) for g in extract_gaps(db, niche_name=niche)]


app.include_router(router)
