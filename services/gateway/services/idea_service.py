from typing import Any

from sqlalchemy.orm import Session

from services.common.config import get_settings
from services.common.exceptions import AppError, NotFoundError
from services.common.models import IdeaVersion, Profile, Verdict
from services.common.schemas.idea_run import (
    CompareResponse,
    IdeaSummary,
    IdeaVersionResponse,
)
from services.common.schemas.profile import GoalType
from services.common.schemas.verdict import (
    ChallengeRequest,
    DimensionName,
    DimensionScoreSchema,
    GateInputs,
    GateResults,
    SensitivityFlip,
    SensitivitySummary,
    StabilityLabel,
    VerdictLabel,
    VerdictRequest,
    VerdictResponse,
    VerdictVersions,
    WhatIfOption,
)
from services.gateway.repositories.idea_repo import IdeaRepository
from services.gateway.repositories.user_repo import UserRepository
from services.verdict.config_loader import load_verdict_config
from services.verdict.engine import compute_verdict, compute_what_if


def verdict_model_to_schema(verdict: Verdict, idea_id: str, version_num: int) -> VerdictResponse:
    scores = [
        DimensionScoreSchema(
            dimension=DimensionName(ds.dimension),
            score=ds.score,
            confidence=ds.confidence,
            evidence_ids=list(ds.evidence_ids or []),
            features=dict(ds.features or {}),
            reason=ds.reason,
            rubric_version=ds.rubric_version,
            model=ds.model,
        )
        for ds in verdict.dimension_scores
    ]
    sens_raw: dict[str, Any] = dict(verdict.sensitivity or {})
    flips = [SensitivityFlip(**f) for f in sens_raw.get("flips", [])]
    return VerdictResponse(
        idea_id=idea_id,
        version=version_num,
        run_id=verdict.run_id or "run_local",
        verdict=VerdictLabel(verdict.verdict),
        stability=StabilityLabel(verdict.stability),
        score=verdict.score,
        confidence=verdict.confidence,
        gates=GateResults(**dict(verdict.gates or {})),
        weights={k: float(v) for k, v in dict(verdict.weights or {}).items()},
        thresholds={k: float(v) for k, v in dict(verdict.thresholds or {}).items()},
        scores=scores,
        weakest_dimension=(
            DimensionName(verdict.weakest_dimension) if verdict.weakest_dimension else None
        ),
        what_would_make_go=[
            WhatIfOption(**o) for o in list(verdict.what_would_make_go or [])
        ],
        sensitivity=SensitivitySummary(
            runs=int(sens_raw.get("runs", 0)),
            flipped=int(sens_raw.get("flipped", 0)),
            flips=flips,
        ),
        versions=VerdictVersions(**dict(verdict.versions or {})),
        summary_reason=verdict.summary_reason,
    )


def version_model_to_schema(iv: IdeaVersion) -> IdeaVersionResponse:
    latest_verdict = iv.verdicts[-1] if iv.verdicts else None
    verdict_schema = (
        verdict_model_to_schema(latest_verdict, iv.idea_id, iv.version)
        if latest_verdict is not None
        else None
    )
    return IdeaVersionResponse(
        id=iv.id,
        idea_id=iv.idea_id,
        version=iv.version,
        text=iv.text,
        structured_data=dict(iv.structured_data or {}),
        verdict=verdict_schema,
        created_at=iv.created_at,
    )


class IdeaService:
    def __init__(self, db: Session) -> None:
        self.idea_repo = IdeaRepository(db)
        self.user_repo = UserRepository(db)

    def list_ideas(self, user_id: str) -> list[IdeaSummary]:
        ideas = self.idea_repo.list_ideas_for_user(user_id)
        summaries: list[IdeaSummary] = []
        for idea in ideas:
            latest_ver = idea.versions[-1] if idea.versions else None
            latest_vrd = (
                latest_ver.verdicts[-1] if (latest_ver and latest_ver.verdicts) else None
            )
            summaries.append(
                IdeaSummary(
                    id=idea.id,
                    user_id=idea.user_id,
                    title=idea.title,
                    source=idea.source,
                    latest_version=latest_ver.version if latest_ver else 1,
                    latest_verdict=latest_vrd.verdict if latest_vrd else None,
                    latest_score=latest_vrd.score if latest_vrd else None,
                    created_at=idea.created_at,
                )
            )
        return summaries

    def get_versions(self, user_id: str, idea_id: str) -> list[IdeaVersionResponse]:
        idea = self.idea_repo.get_idea_for_user(idea_id, user_id)
        if idea is None:
            raise NotFoundError("Idea not found")
        versions = self.idea_repo.get_versions(idea.id)
        return [version_model_to_schema(v) for v in versions]

    def compare_ideas(self, user_id: str, left_id: str, right_id: str) -> CompareResponse:
        left_idea = self.idea_repo.get_idea_for_user(left_id, user_id)
        right_idea = self.idea_repo.get_idea_for_user(right_id, user_id)
        if left_idea is None or right_idea is None:
            raise NotFoundError("One or both ideas not found")

        left_ver = self.idea_repo.get_latest_version(left_idea.id)
        right_ver = self.idea_repo.get_latest_version(right_idea.id)
        if left_ver is None or right_ver is None:
            raise NotFoundError("Idea version not found")

        left_resp = version_model_to_schema(left_ver)
        right_resp = version_model_to_schema(right_ver)

        diffs: dict[str, float] = {}
        if left_resp.verdict and right_resp.verdict:
            left_map = {s.dimension.value: s.score for s in left_resp.verdict.scores}
            right_map = {s.dimension.value: s.score for s in right_resp.verdict.scores}
            for dim in DimensionName:
                diffs[dim.value] = round(
                    left_map.get(dim.value, 0.0) - right_map.get(dim.value, 0.0), 2
                )

        return CompareResponse(left=left_resp, right=right_resp, dimension_diffs=diffs)

    def _build_verdict_request_from_version(
        self,
        idea_id: str,
        latest_ver: IdeaVersion,
        profile: Profile,
        *,
        version_override: int | None = None,
    ) -> VerdictRequest:
        if not latest_ver.verdicts:
            raise AppError("Idea has no verdict yet; run validation first")

        latest_vrd = latest_ver.verdicts[-1]
        structured = dict(latest_ver.structured_data or {})
        gate_raw = dict(structured.get("gate_inputs", {}))
        available_hours = profile.hours_per_week * profile.weeks_available * profile.team_size

        gate_inputs = GateInputs(
            n_sources=int(gate_raw.get("n_sources", 0)),
            n_platforms=int(gate_raw.get("n_platforms", 0)),
            estimated_hours=float(gate_raw.get("estimated_hours", 0.0)),
            available_hours=available_hours,
            risk_blocker=gate_raw.get("risk_blocker"),
            duplicate_product=gate_raw.get("duplicate_product"),
        )
        scores = [
            DimensionScoreSchema(
                dimension=DimensionName(ds.dimension),
                score=ds.score,
                confidence=ds.confidence,
                evidence_ids=list(ds.evidence_ids or []),
                features=dict(ds.features or {}),
                reason=ds.reason,
                rubric_version=ds.rubric_version,
                model=ds.model,
            )
            for ds in latest_vrd.dimension_scores
        ]
        return VerdictRequest(
            idea_id=idea_id,
            version=version_override or latest_ver.version,
            run_id=latest_vrd.run_id or "run_local",
            goal=GoalType(profile.goal),
            scores=scores,
            gate_inputs=gate_inputs,
        )

    def challenge_idea(
        self,
        user_id: str,
        idea_id: str,
        payload: ChallengeRequest,
    ) -> VerdictResponse:
        idea = self.idea_repo.get_idea_for_user(idea_id, user_id)
        if idea is None:
            raise NotFoundError("Idea not found")
        latest_ver = self.idea_repo.get_latest_version(idea.id)
        profile = self.user_repo.get_profile(user_id)
        if latest_ver is None or profile is None:
            raise NotFoundError("Idea version or profile not found")

        # Validate objections via Critic rule: only evidence-backed objections accepted
        validated_objections = []
        for obj in payload.objections:
            copy = obj.model_copy(deep=True)
            copy.critic_accepted = bool(copy.evidence_ids)
            validated_objections.append(copy)

        req = self._build_verdict_request_from_version(idea.id, latest_ver, profile)
        req.challenge_objections = validated_objections
        cfg = load_verdict_config(get_settings().verdict_config_path)
        result = compute_verdict(req, config=cfg)

        new_ver = self.idea_repo.create_next_version(
            idea=idea,
            text=latest_ver.text,
            structured_data={
                **dict(latest_ver.structured_data or {}),
                "challenge_objections": [o.model_dump() for o in validated_objections],
            },
        )
        result.version = new_ver.version
        self.idea_repo.save_verdict(version_id=new_ver.id, run_id=req.run_id, result=result)
        return result

    def whatif_idea(
        self,
        user_id: str,
        idea_id: str,
        dimension: DimensionName | None = None,
        delta: float | None = None,
        apply: bool = False,
    ) -> VerdictResponse:
        idea = self.idea_repo.get_idea_for_user(idea_id, user_id)
        if idea is None:
            raise NotFoundError("Idea not found")
        latest_ver = self.idea_repo.get_latest_version(idea.id)
        profile = self.user_repo.get_profile(user_id)
        if latest_ver is None or profile is None:
            raise NotFoundError("Idea version or profile not found")

        req = self._build_verdict_request_from_version(idea.id, latest_ver, profile)
        cfg = load_verdict_config(get_settings().verdict_config_path)
        whatif = compute_what_if(req, dimension=dimension, delta=delta, config=cfg)

        if not apply or whatif.applied is None:
            return whatif.applied or whatif.baseline

        new_ver = self.idea_repo.create_next_version(
            idea=idea,
            text=f"{latest_ver.text}\n[What-if applied: {dimension} {delta:+.2f}]",
            structured_data={
                **dict(latest_ver.structured_data or {}),
                "whatif_applied": {"dimension": str(dimension), "delta": delta},
            },
        )
        applied_res = whatif.applied
        applied_res.version = new_ver.version
        self.idea_repo.save_verdict(version_id=new_ver.id, run_id=req.run_id, result=applied_res)
        return applied_res
