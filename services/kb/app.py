from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from services.common.config import get_settings
from services.common.database import check_db_ready, get_db
from services.common.exceptions import register_exception_handlers
from services.common.health import ready_or_503
from services.common.logging import configure_logging
from services.common.schemas.common import HealthResponse, ReadyResponse
from services.common.schemas.knowledge import EvidenceItemSchema
from services.kb.retrieval import cached_search
from services.kb.search import get_kb_coverage

settings = get_settings()
configure_logging(service_name="kb", level=settings.log_level)

app = FastAPI(
    title="M6 Knowledge Base (RAG)",
    version="0.1.0",
    description="Hybrid search with reranking, filters, citations, and coverage tracking.",
)
register_exception_handlers(app)
router = APIRouter()


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=10, ge=1, le=50)
    source: str | None = None
    niche: str | None = None
    date_from: date | None = None
    date_to: date | None = None


class SearchResultItem(BaseModel):
    evidence: EvidenceItemSchema
    score: float
    card_name: str
    niche_tags: list[str]
    published_at: date | None = None
    card_summary: str = ""
    card_customer: str = ""


class SearchResponse(BaseModel):
    query: str
    total: int
    results: list[SearchResultItem]
    cache_hit: bool = False
    vector_backend: str = "local"


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="kb")


@router.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    return ready_or_503("kb", {"database": check_db_ready()})


@router.get("/coverage")
def coverage(db: Annotated[Session, Depends(get_db)]) -> dict[str, object]:
    return get_kb_coverage(db)


@router.post("/search", response_model=SearchResponse)
def post_search(
    payload: SearchRequest,
    db: Annotated[Session, Depends(get_db)],
) -> SearchResponse:
    hits, cache_hit = cached_search(
        db,
        query=payload.query,
        top_k=payload.top_k,
        source=payload.source,
        niche=payload.niche,
        date_from=payload.date_from,
        date_to=payload.date_to,
    )
    items = [
        SearchResultItem(
            evidence=h.evidence,
            score=h.score,
            card_name=h.card_name,
            niche_tags=h.niche_tags,
            published_at=h.published_at,
            card_summary=h.card_summary,
            card_customer=h.card_customer,
        )
        for h in hits
    ]
    return SearchResponse(
        query=payload.query,
        total=len(items),
        results=items,
        cache_hit=cache_hit,
        vector_backend=hits[0].vector_backend if hits else "local",
    )


app.include_router(router)
