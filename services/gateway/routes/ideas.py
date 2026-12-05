from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.common.database import get_db
from services.common.models import User
from services.common.models.knowledge import Card, EvidenceChunk
from services.common.schemas.idea_run import (
    CompareResponse,
    ConversationResponse,
    IdeaSummary,
    IdeaVersionResponse,
)
from services.common.schemas.verdict import (
    ChallengeRequest,
    ChallengeResponse,
    DimensionName,
    VerdictResponse,
)
from services.gateway.security import get_current_user
from services.gateway.services.idea_service import IdeaService

router = APIRouter(tags=["ideas"])


class IdeaWhatIfBody(BaseModel):
    dimension: DimensionName | None = None
    delta: float | None = None
    apply: bool = False


@router.get("/evidence/sources")
def evidence_sources(
    ids: Annotated[list[str], Query(min_length=1, max_length=50)],
    _current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, str]:
    """Resolve public citation URLs, including evidence ingested after the snapshot."""
    rows = db.execute(
        select(EvidenceChunk.id, Card.url)
        .join(Card, Card.id == EvidenceChunk.card_id)
        .where(EvidenceChunk.id.in_(ids))
    )
    return {chunk_id: url for chunk_id, url in rows if url.startswith(("https://", "http://"))}


@router.get("/ideas", response_model=list[IdeaSummary])
def list_ideas(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[IdeaSummary]:
    return IdeaService(db).list_ideas(current_user.id)


@router.get("/ideas/{idea_id}/versions", response_model=list[IdeaVersionResponse])
def get_idea_versions(
    idea_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[IdeaVersionResponse]:
    return IdeaService(db).get_versions(current_user.id, idea_id)


@router.get("/ideas/{idea_id}/conversation", response_model=ConversationResponse)
def get_conversation(
    idea_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ConversationResponse:
    return IdeaService(db).get_conversation(current_user.id, idea_id)


@router.get("/compare", response_model=CompareResponse)
def compare_ideas(
    left_id: Annotated[str, Query()],
    right_id: Annotated[str, Query()],
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> CompareResponse:
    return IdeaService(db).compare_ideas(current_user.id, left_id, right_id)


@router.post("/ideas/{idea_id}/challenge", response_model=ChallengeResponse)
def challenge_idea(
    idea_id: str,
    payload: ChallengeRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ChallengeResponse:
    return IdeaService(db).challenge_idea(current_user.id, idea_id, payload)


@router.post("/ideas/{idea_id}/whatif", response_model=VerdictResponse)
def whatif_idea(
    idea_id: str,
    background: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    payload: Annotated[IdeaWhatIfBody | None, Body()] = None,
) -> VerdictResponse:
    body = payload or IdeaWhatIfBody()
    return IdeaService(db).whatif_idea(
        current_user.id,
        idea_id,
        dimension=body.dimension,
        delta=body.delta,
        apply=body.apply,
        background=background,
    )
