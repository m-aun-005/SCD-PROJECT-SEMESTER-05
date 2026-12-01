from fastapi import FastAPI

from services.common.config import get_settings
from services.common.exceptions import register_exception_handlers
from services.common.logging import configure_logging
from services.common.schemas.common import HealthResponse, ReadyResponse
from services.common.schemas.verdict import (
    VerdictRequest,
    VerdictResponse,
    WhatIfRequest,
    WhatIfResponse,
)
from services.verdict.config_loader import load_verdict_config
from services.verdict.engine import compute_verdict, compute_what_if

settings = get_settings()
configure_logging(service_name="verdict", level=settings.log_level)

app = FastAPI(
    title="M11 Verdict Engine",
    version="0.1.0",
    description="Deterministic Go / No-Go Verdict Engine (no LLM).",
)
register_exception_handlers(app)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="verdict")


@app.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    cfg = load_verdict_config(settings.verdict_config_path)
    return ReadyResponse(
        status="ready",
        service="verdict",
        checks={"config_loaded": bool(cfg.weights)},
    )


@app.post("/verdict", response_model=VerdictResponse)
def post_verdict(payload: VerdictRequest) -> VerdictResponse:
    cfg = load_verdict_config(settings.verdict_config_path, overrides=payload.config_overrides)
    return compute_verdict(payload, config=cfg)


@app.post("/whatif", response_model=WhatIfResponse)
def post_whatif(payload: WhatIfRequest) -> WhatIfResponse:
    cfg = load_verdict_config(
        settings.verdict_config_path,
        overrides=payload.verdict_request.config_overrides,
    )
    return compute_what_if(
        payload.verdict_request,
        dimension=payload.dimension,
        delta=payload.delta,
        config=cfg,
    )
