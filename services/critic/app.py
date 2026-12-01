from fastapi import FastAPI
from pydantic import BaseModel, Field

from services.common.config import get_settings
from services.common.exceptions import register_exception_handlers
from services.common.logging import configure_logging
from services.common.schemas.common import HealthResponse, ReadyResponse
from services.critic.guardrails import ClaimInput, verify_claims

settings = get_settings()
configure_logging(service_name="critic", level=settings.log_level)

app = FastAPI(
    title="M12 Critic and Guardrails",
    version="0.1.0",
    description="Verifies claims against evidence IDs and defends against prompt injection.",
)
register_exception_handlers(app)


class ClaimItem(BaseModel):
    claim: str
    evidence_ids: list[str] = Field(default_factory=list)


class CheckRequest(BaseModel):
    claims: list[ClaimItem]
    valid_evidence_ids: list[str] = Field(default_factory=list)
    allow_profile_ids: bool = True


class ClaimVerdict(BaseModel):
    claim: str
    supported: bool
    valid_evidence_ids: list[str]
    rejected_evidence_ids: list[str]
    reason: str


class CheckResponse(BaseModel):
    results: list[ClaimVerdict]


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="critic")


@app.get("/ready", response_model=ReadyResponse)
def ready() -> ReadyResponse:
    return ReadyResponse(status="ready", service="critic", checks={"guardrails": True})


@app.post("/check", response_model=CheckResponse)
def post_check(payload: CheckRequest) -> CheckResponse:
    checked = verify_claims(
        [ClaimInput(claim=c.claim, evidence_ids=c.evidence_ids) for c in payload.claims],
        valid_evidence_ids=set(payload.valid_evidence_ids),
        allow_profile_ids=payload.allow_profile_ids,
    )
    return CheckResponse(
        results=[
            ClaimVerdict(
                claim=r.claim,
                supported=r.supported,
                valid_evidence_ids=r.valid_evidence_ids,
                rejected_evidence_ids=r.rejected_evidence_ids,
                reason=r.reason,
            )
            for r in checked
        ]
    )
