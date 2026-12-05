from typing import Annotated, Any

from fastapi import Depends, FastAPI
from fastapi.responses import HTMLResponse, PlainTextResponse
from sqlalchemy.orm import Session

from services.agentops.pages import (
    recent_run_ids,
    render_dashboard,
    render_drift,
    render_trace,
)
from services.agentops.tracker import (
    append_trace_record,
    compute_dashboard_summary,
    compute_drift_report,
    read_trace_records,
)
from services.common.config import get_settings
from services.common.database import check_db_ready, get_db
from services.common.exceptions import register_exception_handlers
from services.common.health import ready_or_503
from services.common.logging import configure_logging
from services.common.schemas.common import HealthResponse, ReadyResponse
from services.common.schemas.idea_run import TraceRecordSchema

settings = get_settings()
configure_logging(service_name="agentops", level=settings.log_level)

app = FastAPI(
    title="M13 AgenticOps",
    version="0.1.0",
    description="Tracing, budgets, drift reports, evaluation harness, and metrics.",
)
register_exception_handlers(app)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="agentops")


@app.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    return ready_or_503("agentops", {"database": check_db_ready()})


@app.post("/trace", response_model=TraceRecordSchema)
def post_trace(record: TraceRecordSchema) -> TraceRecordSchema:
    append_trace_record(record, traces_dir=get_settings().traces_dir)
    return record


@app.get("/runs/{run_id}/trace", response_model=list[TraceRecordSchema])
def get_run_trace(run_id: str) -> list[TraceRecordSchema]:
    return read_trace_records(run_id, traces_dir=get_settings().traces_dir)


@app.get("/drift")
def get_drift(db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    return compute_drift_report(db)


@app.get("/dashboard")
def get_dashboard(db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    return compute_dashboard_summary(db, traces_dir=get_settings().traces_dir)


@app.get("/metrics", response_class=PlainTextResponse)
def get_prometheus_metrics(db: Annotated[Session, Depends(get_db)]) -> str:
    dash = compute_dashboard_summary(db, traces_dir=get_settings().traces_dir)
    lines = [
        f"idea_validator_verdicts_total {dash['verdicts_total']}",
        f"idea_validator_total_cost_usd {dash['total_cost_usd']}",
        f"idea_validator_cost_per_verdict_usd {dash['cost_per_verdict_usd']}",
        f"idea_validator_approvals_total {dash['approvals_total']}",
        f"idea_validator_trace_steps_total {dash['total_trace_steps']}",
        f"idea_validator_cache_hit_rate {dash['cache_hit_rate']}",
        f"idea_validator_trace_errors_total {dash['trace_errors_count']}",
        f"idea_validator_fallbacks_total {dash['fallbacks_total']}",
        f"idea_validator_blocked_injections_total {dash['blocked_injections_total']}",
    ]
    return "\n".join(lines) + "\n"


@app.get("/dashboard/page", response_class=HTMLResponse)
def dashboard_page(db: Annotated[Session, Depends(get_db)]) -> str:
    """Dashboard page: cost per verdict, latency per agent, cache hits, fallbacks, approvals,
    blocked injections, verdict distribution and the drift report."""
    traces_dir = get_settings().traces_dir
    return render_dashboard(
        compute_dashboard_summary(db, traces_dir=traces_dir),
        compute_drift_report(db),
        recent_run_ids(traces_dir),
    )


@app.get("/runs/{run_id}/trace/page", response_class=HTMLResponse)
def run_trace_page(run_id: str) -> str:
    return render_trace(run_id, read_trace_records(run_id, traces_dir=get_settings().traces_dir))


@app.get("/drift/page", response_class=HTMLResponse)
def drift_page(db: Annotated[Session, Depends(get_db)]) -> str:
    return render_drift(compute_drift_report(db))
