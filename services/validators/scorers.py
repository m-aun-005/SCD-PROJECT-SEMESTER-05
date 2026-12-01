from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml

from services.common.config import get_settings
from services.common.llm.client import LLMClient, load_prompt_template
from services.common.schemas.knowledge import EvidenceItemSchema
from services.common.schemas.profile import StudentProfileOut
from services.common.schemas.verdict import DimensionName, DimensionScoreSchema
from services.critic.guardrails import (
    ClaimInput,
    sanitize_evidence_for_prompt,
    verify_claims,
)


@dataclass
class ScorerCallTelemetry:
    agent: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    retries: int = 0
    model: str = ""
    error: str | None = None
    abstained: bool = False


@dataclass
class ValidationScoringOutput:
    scores: list[DimensionScoreSchema]
    telemetry: list[ScorerCallTelemetry] = field(default_factory=list)
    blocked_injections: int = 0


def _load_rubric(dimension: DimensionName, rubrics_dir: str = "rubrics") -> dict[str, Any]:
    path = Path(rubrics_dir) / f"{dimension.value}.yaml"
    if not path.exists():
        return {
            "dimension": dimension.value,
            "rubric_version": f"{dimension.value}@v1",
            "anchors": {},
        }
    return dict(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def compute_evidence_features(
    evidence: list[EvidenceItemSchema],
    profile: StudentProfileOut,
    estimated_hours: float,
    idea_text: str,
) -> dict[str, Any]:
    sources = {e.source for e in evidence}
    lower_text = idea_text.lower()
    matched_skills = sum(1 for sk in profile.skills if sk.lower() in lower_text)
    skill_ratio = round(matched_skills / max(1, len(profile.skills)), 2) if profile.skills else 0.5
    return {
        "n_sources": len({e.card_id for e in evidence}),
        "n_platforms": len(sources),
        "n_chunks": len(evidence),
        "estimated_hours": estimated_hours,
        "available_hours": profile.total_available_hours,
        "skill_overlap_ratio": skill_ratio,
        "compute": profile.compute.value,
        "goal": profile.goal.value,
    }


def _abstain_score(
    dim: DimensionName,
    rubric_version: str,
    features: dict[str, Any],
    reason: str,
) -> DimensionScoreSchema:
    return DimensionScoreSchema(
        dimension=dim,
        score=0.0,
        confidence=0.0,
        evidence_ids=[],
        features=features,
        reason=f"Abstained: {reason}",
        rubric_version=rubric_version,
        model="abstained",
    )


def _try_m10_score(
    m10_url: str,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.post(f"{m10_url.rstrip('/')}/score", json=payload)
            if resp.status_code == 200:
                data = resp.json()
                return data if isinstance(data, dict) else None
    except Exception:
        return None
    return None


def _score_group(
    *,
    agent_name: str,
    dimensions: tuple[DimensionName, ...],
    idea_title: str,
    idea_text: str,
    profile: StudentProfileOut,
    evidence: list[EvidenceItemSchema],
    features: dict[str, Any],
    llm: LLMClient,
    use_m10: bool = False,
) -> tuple[list[DimensionScoreSchema], ScorerCallTelemetry, int]:
    settings = get_settings()
    rubrics = {d: _load_rubric(d, settings.rubrics_dir) for d in dimensions}
    sanitized_block, blocked_inj, valid_ids = sanitize_evidence_for_prompt(evidence)
    system_prompt = load_prompt_template("scorer", "v1")

    # External dimensions require real KB evidence; if none, abstain immediately without guessing
    requires_kb_evidence = any(
        d not in {DimensionName.FEASIBILITY, DimensionName.LEARNING} for d in dimensions
    )
    if requires_kb_evidence and not evidence:
        abstained = [
            _abstain_score(
                d,
                str(rubrics[d].get("rubric_version", f"{d.value}@v1")),
                features,
                "no evidence retrieved from knowledge base",
            )
            for d in dimensions
        ]
        return (
            abstained,
            ScorerCallTelemetry(agent=agent_name, abstained=True, error="empty_evidence"),
            blocked_inj,
        )

    rubric_text = "\n".join(
        f"- {d.value} ({rubrics[d].get('rubric_version', 'v1')}): {rubrics[d].get('anchors', {})}"
        for d in dimensions
    )
    expected_keys = ", ".join(d.value for d in dimensions)
    user_prompt = (
        f"IDEA TITLE: {idea_title}\n"
        f"IDEA DESCRIPTION: {idea_text}\n"
        f"STUDENT PROFILE: goal={profile.goal.value}, skills={profile.skills}, "
        f"available_hours={profile.total_available_hours}, compute={profile.compute.value}\n"
        f"COMPUTED FEATURES: {features}\n"
        f"RUBRICS:\n{rubric_text}\n"
        f"EVIDENCE:\n{sanitized_block or '(none)'}\n\n"
        f'Return JSON with key "scores" mapping [{expected_keys}] to '
        '{"score": 0..5, "confidence": 0..1, "evidence_ids": [...], "reason": "..."}.'
    )

    telemetry = ScorerCallTelemetry(agent=agent_name)
    parsed: dict[str, Any] | None = None
    model_used = llm.model

    if use_m10 and len(dimensions) == 1:
        m10_res = _try_m10_score(
            settings.scorer_service_url,
            {
                "dimension": dimensions[0].value,
                "rubric_version": rubrics[dimensions[0]].get("rubric_version", "v1"),
                "idea": f"{idea_title}: {idea_text}",
                "evidence": [e.model_dump(mode="json") for e in evidence],
            },
        )
        if m10_res is not None and "score" in m10_res:
            parsed = {"scores": {dimensions[0].value: m10_res}}
            model_used = str(m10_res.get("model", "scorer-lora"))

    if parsed is None:
        try:
            resp = llm.chat(system_prompt=system_prompt, user_prompt=user_prompt, json_mode=True)
            telemetry.tokens_in = resp.tokens_in
            telemetry.tokens_out = resp.tokens_out
            telemetry.cost_usd = resp.cost_usd
            telemetry.latency_ms = resp.latency_ms
            telemetry.retries = resp.retries
            model_used = resp.model
            parsed = resp.parsed_json
        except Exception as exc:
            telemetry.error = str(exc)
            telemetry.abstained = True
            abstained = [
                _abstain_score(
                    d,
                    str(rubrics[d].get("rubric_version", f"{d.value}@v1")),
                    features,
                    f"scorer call failed ({exc})",
                )
                for d in dimensions
            ]
            return abstained, telemetry, blocked_inj

    telemetry.model = model_used
    if not isinstance(parsed, dict) or not isinstance(parsed.get("scores"), dict):
        telemetry.error = "invalid_json_schema"
        telemetry.abstained = True
        abstained = [
            _abstain_score(
                d,
                str(rubrics[d].get("rubric_version", f"{d.value}@v1")),
                features,
                "invalid JSON output from scorer",
            )
            for d in dimensions
        ]
        return abstained, telemetry, blocked_inj

    raw_scores: dict[str, Any] = parsed["scores"]
    results: list[DimensionScoreSchema] = []

    for dim in dimensions:
        rubric_ver = str(rubrics[dim].get("rubric_version", f"{dim.value}@v1"))
        entry = raw_scores.get(dim.value)
        if not isinstance(entry, dict):
            results.append(_abstain_score(dim, rubric_ver, features, "missing dimension in output"))
            telemetry.abstained = True
            continue

        try:
            score_val = float(entry["score"])
            conf_val = float(entry["confidence"])
            ev_ids = [str(x) for x in entry.get("evidence_ids", [])]
            reason = str(entry.get("reason", ""))
        except (KeyError, TypeError, ValueError):
            results.append(_abstain_score(dim, rubric_ver, features, "malformed score fields"))
            telemetry.abstained = True
            continue

        allow_profile = dim in {DimensionName.FEASIBILITY, DimensionName.LEARNING}
        if not ev_ids and allow_profile:
            ev_ids = ["profile#hours" if dim == DimensionName.FEASIBILITY else "profile#goal"]

        claim_check = verify_claims(
            [ClaimInput(claim=reason or dim.value, evidence_ids=ev_ids)],
            valid_evidence_ids=valid_ids,
            allow_profile_ids=allow_profile,
        )[0]
        if not claim_check.supported:
            results.append(
                _abstain_score(dim, rubric_ver, features, "no verified evidence IDs cited")
            )
            telemetry.abstained = True
            continue

        results.append(
            DimensionScoreSchema(
                dimension=dim,
                score=min(5.0, max(0.0, round(score_val, 2))),
                confidence=min(1.0, max(0.0, round(conf_val, 2))),
                evidence_ids=claim_check.valid_evidence_ids,
                features=features,
                reason=reason,
                rubric_version=rubric_ver,
                model=model_used,
            )
        )

    return results, telemetry, blocked_inj


def run_parallel_scorers(
    *,
    idea_title: str,
    idea_text: str,
    profile: StudentProfileOut,
    evidence: list[EvidenceItemSchema],
    estimated_hours: float,
    llm_client: LLMClient | None = None,
    use_m10: bool = False,
) -> ValidationScoringOutput:
    """Execute the 4 M9 validation scorers in parallel covering all 6 dimensions."""
    llm = llm_client or LLMClient()
    features = compute_evidence_features(evidence, profile, estimated_hours, idea_text)

    groups: list[tuple[str, tuple[DimensionName, ...]]] = [
        ("demand_pain_scorer", (DimensionName.DEMAND_PAIN,)),
        (
            "competition_diff_scorer",
            (DimensionName.COMPETITION, DimensionName.DIFFERENTIATION),
        ),
        (
            "feasibility_learning_scorer",
            (DimensionName.FEASIBILITY, DimensionName.LEARNING),
        ),
        ("risk_scorer", (DimensionName.RISK,)),
    ]

    all_scores: list[DimensionScoreSchema] = []
    all_telemetry: list[ScorerCallTelemetry] = []
    total_blocked = 0

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(
                _score_group,
                agent_name=agent_name,
                dimensions=dims,
                idea_title=idea_title,
                idea_text=idea_text,
                profile=profile,
                evidence=evidence,
                features=features,
                llm=llm,
                use_m10=use_m10,
            )
            for agent_name, dims in groups
        ]
        for fut in futures:
            grp_scores, tel, blocked = fut.result()
            all_scores.extend(grp_scores)
            all_telemetry.append(tel)
            total_blocked += blocked

    # Keep canonical 6-dimension ordering
    order = {d: i for i, d in enumerate(DimensionName)}
    all_scores.sort(key=lambda s: order[s.dimension])
    return ValidationScoringOutput(
        scores=all_scores,
        telemetry=all_telemetry,
        blocked_injections=total_blocked,
    )
