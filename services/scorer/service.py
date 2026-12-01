import logging
import os
from typing import Any

from pydantic import BaseModel, Field

from services.common.llm.client import LLMClient
from services.common.schemas.knowledge import EvidenceItemSchema
from services.common.schemas.verdict import DimensionName, DimensionScoreSchema

logger = logging.getLogger(__name__)


class ScoreRequest(BaseModel):
    dimension: DimensionName
    rubric_version: str = "v1"
    idea: str = Field(min_length=3, max_length=4000)
    evidence: list[EvidenceItemSchema] = Field(default_factory=list)


class ScoreResponse(BaseModel):
    dimension: DimensionName
    score: float
    confidence: float
    evidence_ids: list[str]
    reason: str
    rubric_version: str
    model: str
    fallback_used: bool = False


def _validate_parsed(
    parsed: dict[str, Any] | None,
    *,
    dim: DimensionName,
    rubric_version: str,
    model_name: str,
    fallback_used: bool,
) -> ScoreResponse | None:
    if not isinstance(parsed, dict):
        return None
    try:
        validated = DimensionScoreSchema(
            dimension=dim,
            score=float(parsed["score"]),
            confidence=float(parsed["confidence"]),
            evidence_ids=[str(x) for x in parsed.get("evidence_ids", [])],
            reason=str(parsed.get("reason", "")),
            rubric_version=rubric_version,
            model=model_name,
        )
    except Exception:
        return None
    return ScoreResponse(
        dimension=validated.dimension,
        score=validated.score,
        confidence=validated.confidence,
        evidence_ids=validated.evidence_ids,
        reason=validated.reason,
        rubric_version=validated.rubric_version,
        model=validated.model,
        fallback_used=fallback_used,
    )


def score_with_fallback(
    payload: ScoreRequest,
    *,
    local_llm: LLMClient | None = None,
    hosted_llm: LLMClient | None = None,
) -> ScoreResponse:
    """Call local fine-tuned M10 model (1 retry on bad JSON), else fall back to hosted LLM."""
    ev_text = " ".join(f"[{e.evidence_id}] {e.quote[:240]}" for e in payload.evidence[:5])
    sys_msg = (
        f"Score the idea on {payload.dimension.value} using rubric {payload.rubric_version}. "
        "Reply with JSON only: "
        '{"score": 0..5, "confidence": 0..1, "evidence_ids": [...], "reason": "..."}.'
    )
    usr_msg = f"IDEA: {payload.idea}\nEVIDENCE: {ev_text or '(none)'}"

    local_url = os.getenv("M10_MODEL_URL", "").strip()
    local_model = os.getenv("M10_MODEL_NAME", "scorer-lora@v1")
    client_local = local_llm
    if client_local is None and local_url:
        client_local = LLMClient(
            provider="m10_local",
            model=local_model,
            api_key=os.getenv("M10_API_KEY", "local"),
            base_url=local_url,
            max_retries=1,
        )

    if client_local is not None:
        try:
            resp = client_local.chat(system_prompt=sys_msg, user_prompt=usr_msg, json_mode=True)
            checked = _validate_parsed(
                resp.parsed_json,
                dim=payload.dimension,
                rubric_version=payload.rubric_version,
                model_name=resp.model,
                fallback_used=False,
            )
            if checked is not None:
                return checked
            logger.warning("M10 local model returned invalid schema; falling back to hosted LLM")
        except Exception as exc:
            logger.warning("M10 local model unavailable (%s); falling back to hosted LLM", exc)

    client_hosted = hosted_llm or LLMClient()
    h_resp = client_hosted.chat(system_prompt=sys_msg, user_prompt=usr_msg, json_mode=True)
    checked_hosted = _validate_parsed(
        h_resp.parsed_json,
        dim=payload.dimension,
        rubric_version=payload.rubric_version,
        model_name=h_resp.model,
        fallback_used=True,
    )
    if checked_hosted is not None:
        return checked_hosted

    # Safe abstention if both return malformed JSON
    return ScoreResponse(
        dimension=payload.dimension,
        score=0.0,
        confidence=0.0,
        evidence_ids=[],
        reason="Abstained: scorer returned invalid schema after retry and fallback.",
        rubric_version=payload.rubric_version,
        model="abstained",
        fallback_used=True,
    )
