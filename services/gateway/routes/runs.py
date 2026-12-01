import json
from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from services.common.database import get_db
from services.common.exceptions import NotFoundError
from services.common.models import User
from services.common.schemas.idea_run import (
    AnswerRequest,
    ApproveRequest,
    DiscoverRequest,
    RunCreatedResponse,
    RunStatusResponse,
    ValidateRequest,
)
from services.gateway.repositories.run_repo import RunRepository
from services.gateway.security import get_current_user
from services.gateway.services.run_service import RunService

router = APIRouter(tags=["runs"])


@router.post("/discover", response_model=RunCreatedResponse, status_code=status.HTTP_202_ACCEPTED)
def start_discover(
    payload: DiscoverRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RunCreatedResponse:
    return RunService(db).start_discover(current_user.id, payload)


@router.post("/validate", response_model=RunCreatedResponse, status_code=status.HTTP_202_ACCEPTED)
def start_validate(
    payload: ValidateRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RunCreatedResponse:
    return RunService(db).start_validate(current_user.id, payload)


@router.get("/runs/{run_id}", response_model=RunStatusResponse)
def get_run(
    run_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RunStatusResponse:
    return RunService(db).get_run_status(current_user.id, run_id)


@router.get("/runs/{run_id}/events")
def stream_run_events(
    run_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    run = RunRepository(db).get_run_for_user(run_id, current_user.id)
    if run is None:
        raise NotFoundError("Run not found")

    events = list(run.events or [])
    final_status = run.status

    def event_stream() -> Iterator[str]:
        for ev in events:
            yield f"event: step\ndata: {json.dumps(ev)}\n\n"
        yield f"event: status\ndata: {json.dumps({'run_id': run_id, 'status': final_status})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/runs/{run_id}/answer", response_model=RunStatusResponse)
def answer_run(
    run_id: str,
    payload: AnswerRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RunStatusResponse:
    return RunService(db).answer_run(current_user.id, run_id, payload)


@router.post("/runs/{run_id}/approve", response_model=RunStatusResponse)
def approve_run(
    run_id: str,
    payload: ApproveRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RunStatusResponse:
    return RunService(db).approve_run(current_user.id, run_id, payload)
