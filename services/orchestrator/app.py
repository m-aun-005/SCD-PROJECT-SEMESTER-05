from fastapi import BackgroundTasks, FastAPI, status
from pydantic import BaseModel

from services.common.config import get_settings
from services.common.database import check_db_ready
from services.common.exceptions import register_exception_handlers
from services.common.health import ready_or_503
from services.common.logging import configure_logging
from services.common.schemas.common import HealthResponse, ReadyResponse
from services.orchestrator.executor import execute_run, llm_available

settings = get_settings()
configure_logging(service_name="orchestrator", level=settings.log_level)

app = FastAPI(
    title="M3 Orchestrator",
    version="0.2.0",
    description="Runs the Discover and Validate workflows as resumable state machines.",
)
register_exception_handlers(app)


class ExecuteAccepted(BaseModel):
    run_id: str
    accepted: bool = True


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="orchestrator")


@app.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    # A missing model does not block readiness: runs then fail with a clear message instead
    db_ok = check_db_ready()
    return ready_or_503(
        "orchestrator", {"database": db_ok, "llm_configured": llm_available()}, ok=db_ok
    )


@app.post(
    "/execute/{run_id}", response_model=ExecuteAccepted, status_code=status.HTTP_202_ACCEPTED
)
def post_execute(run_id: str, background: BackgroundTasks) -> ExecuteAccepted:
    """Called by the gateway (M1). Runs the stored run to its next stop in the background."""
    background.add_task(execute_run, run_id)
    return ExecuteAccepted(run_id=run_id)
