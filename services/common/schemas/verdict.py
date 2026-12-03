from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from services.common.schemas.profile import GoalType


class DimensionName(StrEnum):
    DEMAND_PAIN = "demand_pain"
    COMPETITION = "competition"
    DIFFERENTIATION = "differentiation"
    FEASIBILITY = "feasibility"
    RISK = "risk"
    LEARNING = "learning"


FIRST_FIVE_DIMENSIONS: tuple[DimensionName, ...] = (
    DimensionName.DEMAND_PAIN,
    DimensionName.COMPETITION,
    DimensionName.DIFFERENTIATION,
    DimensionName.FEASIBILITY,
    DimensionName.RISK,
)

ALL_DIMENSIONS: tuple[DimensionName, ...] = (
    DimensionName.DEMAND_PAIN,
    DimensionName.COMPETITION,
    DimensionName.DIFFERENTIATION,
    DimensionName.FEASIBILITY,
    DimensionName.RISK,
    DimensionName.LEARNING,
)


class VerdictLabel(StrEnum):
    GO = "GO"
    PIVOT = "PIVOT"
    NO_GO = "NO-GO"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class StabilityLabel(StrEnum):
    STABLE = "STABLE"
    BORDERLINE = "BORDERLINE"


class DimensionScoreSchema(BaseModel):
    dimension: DimensionName
    score: float = Field(ge=0.0, le=5.0)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: list[str] = Field(default_factory=list)
    features: dict[str, Any] = Field(default_factory=dict)
    reason: str = ""
    rubric_version: str = "v1"
    model: str = "deterministic"


class GateInputs(BaseModel):
    n_sources: int = Field(ge=0)
    n_platforms: int = Field(ge=0)
    estimated_hours: float = Field(ge=0.0)
    available_hours: float = Field(ge=0.0)
    risk_blocker: str | None = None
    duplicate_product: str | None = None


class GateResults(BaseModel):
    evidence: str
    feasibility: str
    risk: str
    duplicate: str
    reasons: list[str] = Field(default_factory=list)


class SensitivityFlip(BaseModel):
    perturbation: str
    resulting_verdict: VerdictLabel
    resulting_score: float


class SensitivitySummary(BaseModel):
    runs: int
    flipped: int
    flips: list[SensitivityFlip] = Field(default_factory=list)


class WhatIfOption(BaseModel):
    dimension: DimensionName
    delta: float
    change: str
    new_score: float
    new_verdict: VerdictLabel
    new_stability: StabilityLabel


class VerdictVersions(BaseModel):
    engine: str
    rubrics: str
    profile_weights: str
    prompts: str = ""
    model: str = ""


class ChallengeObjection(BaseModel):
    dimension: DimensionName
    claim: str
    evidence_ids: list[str] = Field(default_factory=list)
    critic_accepted: bool = False


class VerdictRequest(BaseModel):
    idea_id: str
    version: int = Field(default=1, ge=1)
    run_id: str = "run_local"
    goal: GoalType = GoalType.PORTFOLIO
    scores: list[DimensionScoreSchema]
    gate_inputs: GateInputs
    challenge_objections: list[ChallengeObjection] = Field(default_factory=list)
    config_overrides: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_all_six_dimensions(self) -> "VerdictRequest":
        dims = {s.dimension for s in self.scores}
        expected = set(ALL_DIMENSIONS)
        if len(self.scores) != 6 or dims != expected:
            missing = sorted(d.value for d in expected - dims)
            raise ValueError(
                f"Exactly all 6 unique dimensions are required; missing={missing}"
            )
        return self


class VerdictResponse(BaseModel):
    idea_id: str
    version: int
    run_id: str
    verdict: VerdictLabel
    stability: StabilityLabel
    score: float
    confidence: float
    gates: GateResults
    weights: dict[str, float]
    thresholds: dict[str, float]
    scores: list[DimensionScoreSchema]
    weakest_dimension: DimensionName | None = None
    what_would_make_go: list[WhatIfOption] = Field(default_factory=list)
    sensitivity: SensitivitySummary
    versions: VerdictVersions
    summary_reason: str = ""
    cache_hit: bool = False


class WhatIfRequest(BaseModel):
    verdict_request: VerdictRequest
    dimension: DimensionName | None = None
    delta: float | None = None


class WhatIfResponse(BaseModel):
    baseline: VerdictResponse
    applied: VerdictResponse | None = None
    candidates: list[WhatIfOption] = Field(default_factory=list)


class ChallengeRequest(BaseModel):
    """U8: challenge a claim on the card and/or submit evidence-backed objections.

    ``claim_dimension`` asks the critic to re-check that dimension's claim against its own
    evidence (defend or remove). ``objections`` are counter-claims; the critic decides which are
    evidence-backed (any client-sent ``critic_accepted`` flag is ignored).
    """

    claim_dimension: DimensionName | None = None
    objections: list[ChallengeObjection] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_something_to_check(self) -> "ChallengeRequest":
        if self.claim_dimension is None and not self.objections:
            raise ValueError("Provide claim_dimension and/or at least one objection")
        return self


class ClaimCheckOut(BaseModel):
    target: str
    dimension: DimensionName
    claim: str
    supported: bool
    action: str  # defended | removed | accepted | discarded
    valid_evidence_ids: list[str] = Field(default_factory=list)
    rejected_evidence_ids: list[str] = Field(default_factory=list)
    reason: str = ""


class ChallengeResponse(BaseModel):
    verdict: VerdictResponse
    checks: list[ClaimCheckOut]
    new_version_created: bool
