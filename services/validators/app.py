"""M9 Validation agents as their own container: the four scorers, run in parallel."""

from dataclasses import asdict
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

from services.common.config import get_settings
from services.common.exceptions import register_exception_handlers
from services.common.logging import configure_logging
from services.common.schemas.common import HealthResponse, ReadyResponse
from services.common.schemas.knowledge import EvidenceItemSchema
from services.common.schemas.profile import StudentProfileOut
from services.common.schemas.verdict import DimensionName
from services.validators.scorers import run_parallel_scorers

settings = get_settings()
configure_logging(service_name="validators", level=settings.log_level)

app = FastAPI(title="M9 Validation Agents", version="0.1.0")
register_exception_handlers(app)


class ScoreIdeaRequest(BaseModel):
    idea_title: str = Field(min_length=1, max_length=500)
    idea_text: str
    profile: StudentProfileOut
    evidence: list[EvidenceItemSchema] = Field(default_factory=list)
    estimated_hours: float = Field(ge=0)
    extra_features: dict[str, Any] | None = None
    dimensions: list[DimensionName] | None = None


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="validators")


@app.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    return ReadyResponse(status="ready", service="validators", checks={"rubrics": True})


@app.post("/score-idea")
def score_idea(payload: ScoreIdeaRequest) -> dict[str, Any]:
    out = run_parallel_scorers(
        idea_title=payload.idea_title,
        idea_text=payload.idea_text,
        profile=payload.profile,
        evidence=payload.evidence,
        estimated_hours=payload.estimated_hours,
        extra_features=payload.extra_features,
        dimensions=set(payload.dimensions) if payload.dimensions else None,
    )
    return {
        "scores": [s.model_dump(mode="json") for s in out.scores],
        "telemetry": [asdict(t) for t in out.telemetry],
        "blocked_injections": out.blocked_injections,
        "flags": out.flags,
    }
