import os

from fastapi import FastAPI

from services.common.config import get_settings
from services.common.exceptions import register_exception_handlers
from services.common.health import ready_or_503
from services.common.logging import configure_logging
from services.common.schemas.common import HealthResponse, ReadyResponse
from services.scorer.service import ScoreRequest, ScoreResponse, score_with_fallback

settings = get_settings()
configure_logging(service_name="scorer", level=settings.log_level)

app = FastAPI(
    title="M10 Scoring Model",
    version="0.1.0",
    description="Fine-tuned 1B-3B LoRA rubric scorer with schema retry and hosted LLM fallback.",
)
register_exception_handlers(app)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="scorer")


@app.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    has_local = bool(os.getenv("M10_MODEL_URL", "").strip())
    has_hosted = bool(get_settings().llm_api_key)
    return ready_or_503(
        "scorer",
        {"local_model_configured": has_local, "hosted_fallback_configured": has_hosted},
        ok=has_local or has_hosted,
    )


@app.post("/score", response_model=ScoreResponse)
def post_score(payload: ScoreRequest) -> ScoreResponse:
    return score_with_fallback(payload)
