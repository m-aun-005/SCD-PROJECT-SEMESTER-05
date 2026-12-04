import json
import time
from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from services.common.database import get_db, get_session_factory
from services.common.exceptions import NotFoundError
from services.common.models import User
from services.common.schemas.idea_run import (
    PAUSED_STATUSES,
    TERMINAL_STATUSES,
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
    background: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RunCreatedResponse:
    return RunService(db, background=background).start_discover(current_user.id, payload)


@router.post("/validate", response_model=RunCreatedResponse, status_code=status.HTTP_202_ACCEPTED)
def start_validate(
    payload: ValidateRequest,
    background: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RunCreatedResponse:
    return RunService(db, background=background).start_validate(current_user.id, payload)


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
    timeout_s: Annotated[float, Query(ge=1.0, le=600.0)] = 300.0,
    poll_s: Annotated[float, Query(ge=0.1, le=5.0)] = 0.5,
) -> StreamingResponse:
    """Live progress (U3): streams each agent step, tool call and spend as it is written.

    Ends with a ``status`` event when the run completes, fails, or pauses for an answer or an
    approval, so the client can show the question / approval prompt.
    """
    if RunRepository(db).get_run_for_user(run_id, current_user.id) is None:
        raise NotFoundError("Run not found")
    user_id = current_user.id

    def event_stream() -> Iterator[str]:
        sent = 0
        deadline = time.monotonic() + timeout_s
        factory = get_session_factory()
        while True:
            with factory() as session:
                run = RunRepository(session).get_run_for_user(run_id, user_id)
                if run is None:
                    return
                events = list(run.events or [])
                status_now = run.status
                spend = run.cost_usd
                pending_q = run.pending_question
                pending_a = run.pending_approval_action
                pending_cost = run.pending_approval_cost_usd
            for ev in events[sent:]:
                yield f"event: step\ndata: {json.dumps(ev)}\n\n"
            sent = len(events)
            stop = status_now in TERMINAL_STATUSES or status_now in PAUSED_STATUSES
            if stop or time.monotonic() >= deadline:
                final = {
                    "run_id": run_id,
                    "status": status_now,
                    "cost_usd": spend,
                    "pending_question": pending_q,
                    "pending_approval_action": pending_a,
                    "pending_approval_cost_usd": pending_cost,
                    "timed_out": not stop,
                }
                yield f"event: status\ndata: {json.dumps(final)}\n\n"
                return
            yield ": keep-alive\n\n"
            time.sleep(poll_s)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/runs/{run_id}/answer", response_model=RunStatusResponse)
def answer_run(
    run_id: str,
    payload: AnswerRequest,
    background: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RunStatusResponse:
    return RunService(db, background=background).answer_run(current_user.id, run_id, payload)


@router.post("/runs/{run_id}/approve", response_model=RunStatusResponse)
def approve_run(
    run_id: str,
    payload: ApproveRequest,
    background: BackgroundTasks,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> RunStatusResponse:
    return RunService(db, background=background).approve_run(current_user.id, run_id, payload)
