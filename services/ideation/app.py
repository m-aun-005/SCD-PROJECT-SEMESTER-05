"""M8 Idea Generator agents as their own container: Ideator, Gap Analyst and Skeptic."""

from dataclasses import asdict
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

from services.analyst.analyzer import NicheGap
from services.common.config import get_settings
from services.common.exceptions import register_exception_handlers
from services.common.llm.client import LLMClient
from services.common.logging import configure_logging
from services.common.schemas.common import HealthResponse, ReadyResponse
from services.common.schemas.knowledge import EvidenceItemSchema
from services.common.schemas.profile import StudentProfileOut
from services.ideation.challenge import run_skeptic_challenge
from services.ideation.debate import run_ideation_debate

settings = get_settings()
configure_logging(service_name="ideation", level=settings.log_level)

app = FastAPI(title="M8 Idea Generator Agents", version="0.1.0")
register_exception_handlers(app)


class GapIn(BaseModel):
    niche: str
    gap_summary: str
    evidence_ids: list[str]
    source_count: int


class DebateRequest(BaseModel):
    profile: StudentProfileOut
    gaps: list[GapIn] = Field(default_factory=list)
    evidence: list[EvidenceItemSchema] = Field(default_factory=list)
    niche_wish: str | None = None
    constraints: str | None = None
    max_ideas: int = Field(default=3, ge=1, le=10)
    max_rounds: int = Field(default=3, ge=1, le=3)


class ChallengeRequestIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    score_lines: str
    evidence_block: str = ""


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="ideation")


@app.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    return ReadyResponse(status="ready", service="ideation", checks={"prompts": True})


@app.post("/debate")
def debate(payload: DebateRequest) -> dict[str, Any]:
    summary = run_ideation_debate(
        profile=payload.profile,
        gaps=[NicheGap(**g.model_dump()) for g in payload.gaps],
        evidence=payload.evidence,
        niche_wish=payload.niche_wish,
        constraints=payload.constraints,
        max_ideas=payload.max_ideas,
        max_rounds=payload.max_rounds,
        llm_client=LLMClient(),
    )
    return asdict(summary)


@app.post("/challenge")
def challenge(payload: ChallengeRequestIn) -> dict[str, Any]:
    return asdict(
        run_skeptic_challenge(
            title=payload.title,
            score_lines=payload.score_lines,
            evidence_block=payload.evidence_block,
            llm=LLMClient(),
        )
    )
