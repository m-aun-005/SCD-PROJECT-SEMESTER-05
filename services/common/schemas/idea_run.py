from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from services.common.schemas.verdict import DimensionScoreSchema, VerdictResponse

# Run lifecycle: queued -> running -> (awaiting_answer | awaiting_approval)* -> terminal
TERMINAL_STATUSES = frozenset({"completed", "failed", "stopped"})
PAUSED_STATUSES = frozenset({"awaiting_answer", "awaiting_approval"})
# Optional approval: declining it continues the run instead of stopping it
ACTION_SCOUT_ON_DEMAND = "scout_on_demand"


class DiscoverRequest(BaseModel):
    niche: str | None = None
    constraints: str | None = None
    max_ideas: int = Field(default=5, ge=1, le=10)


class ValidateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=5000)
    target_user: str = Field(default="", max_length=500)
    estimated_hours: float | None = Field(default=None, gt=0)
    scores: list[DimensionScoreSchema] | None = None
    n_sources: int | None = Field(default=None, ge=0)
    n_platforms: int | None = Field(default=None, ge=0)
    risk_blocker: str | None = None
    duplicate_product: str | None = None


class RunCreatedResponse(BaseModel):
    run_id: str
    idea_id: str | None = None
    workflow_type: str
    status: str


class DiscoverResultItem(BaseModel):
    rank: int
    idea_id: str
    title: str
    description: str = ""
    target_user: str = ""
    niche: str = ""
    verdict: str
    stability: str
    score: float
    confidence: float
    reason: str = ""
    gap_evidence_ids: list[str] = Field(default_factory=list)


class RunStatusResponse(BaseModel):
    run_id: str
    user_id: str
    idea_id: str | None = None
    workflow_type: str
    status: str
    current_step: str
    budget_usd: float
    cost_usd: float
    pending_question: str | None = None
    pending_question_key: str | None = None
    pending_approval_action: str | None = None
    pending_approval_cost_usd: float | None = None
    verdict: VerdictResponse | None = None
    results: list[DiscoverResultItem] = Field(default_factory=list)
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class AnswerRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=2000)


class ApproveRequest(BaseModel):
    decision: str = Field(pattern="^(approve|decline)$")
    action: str = Field(default="deep_search", max_length=120)


class IdeaSummary(BaseModel):
    id: str
    user_id: str
    title: str
    source: str
    latest_version: int
    latest_verdict: str | None = None
    latest_score: float | None = None
    created_at: datetime


class IdeaVersionResponse(BaseModel):
    id: str
    idea_id: str
    version: int
    text: str
    structured_data: dict[str, Any] = Field(default_factory=dict)
    verdict: VerdictResponse | None = None
    created_at: datetime


class ConversationTurn(BaseModel):
    id: int
    role: str  # user | agent
    kind: str
    text: str
    run_id: str | None = None
    ts: datetime


class ConversationResponse(BaseModel):
    idea_id: str
    title: str
    run_id: str | None = None  # the run the chat is following
    turns: list[ConversationTurn] = Field(default_factory=list)
    verdict: VerdictResponse | None = None  # latest version, after any follow-ups


class CompareResponse(BaseModel):
    left: IdeaVersionResponse
    right: IdeaVersionResponse
    dimension_diffs: dict[str, float]


class TraceRecordSchema(BaseModel):
    run_id: str
    step_id: int
    parent_step: int | None = None
    agent: str
    kind: str
    tool: str | None = None
    input: str = ""
    output: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    retries: int = 0
    model: str | None = None
    cache_hit: bool = False
    error: str | None = None
    ts: datetime


class MetricsResponse(BaseModel):
    runs_total: int
    verdicts_total: int
    cache_hits: int
    cache_misses: int
    total_cost_usd: float
    avg_latency_ms: float
    verdict_distribution: dict[str, int]
