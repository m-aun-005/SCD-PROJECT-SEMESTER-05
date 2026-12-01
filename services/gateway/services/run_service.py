import time

from sqlalchemy.orm import Session

from services.common.cache import CacheClient, build_verdict_cache_key
from services.common.config import get_settings
from services.common.exceptions import AppError, NotFoundError
from services.common.models import Idea, IdeaVersion, Profile, Run
from services.common.schemas.idea_run import (
    AnswerRequest,
    ApproveRequest,
    DiscoverRequest,
    MetricsResponse,
    RunCreatedResponse,
    RunStatusResponse,
    ValidateRequest,
)
from services.common.schemas.profile import GoalType
from services.common.schemas.verdict import (
    DimensionName,
    DimensionScoreSchema,
    GateInputs,
    VerdictRequest,
    VerdictResponse,
)
from services.gateway.repositories.idea_repo import IdeaRepository
from services.gateway.repositories.run_repo import RunRepository
from services.gateway.repositories.user_repo import UserRepository
from services.gateway.services.idea_service import verdict_model_to_schema
from services.gateway.services.profile_service import to_profile_out
from services.orchestrator.workflow import run_validate_workflow
from services.verdict.config_loader import load_verdict_config
from services.verdict.engine import compute_verdict


class RunService:
    def __init__(self, db: Session, cache: CacheClient | None = None) -> None:
        self.db = db
        self.run_repo = RunRepository(db)
        self.idea_repo = IdeaRepository(db)
        self.user_repo = UserRepository(db)
        self.cache = cache or CacheClient()

    def start_discover(self, user_id: str, payload: DiscoverRequest) -> RunCreatedResponse:
        profile = self.user_repo.get_profile(user_id)
        if profile is None:
            raise NotFoundError("Profile not found")

        settings = get_settings()
        run = self.run_repo.create_run(
            user_id=user_id,
            idea_id=None,
            workflow_type="discover",
            budget_usd=settings.default_run_budget_usd,
            payload=payload.model_dump(),
        )
        self.run_repo.append_event(
            run,
            agent="orchestrator",
            step="niches",
            message=(
                f"Discover queued for goal={profile.goal}, niche={payload.niche or 'general'}."
            ),
            cost_delta=0.0,
        )
        return RunCreatedResponse(
            run_id=run.id,
            idea_id=None,
            workflow_type=run.workflow_type,
            status=run.status,
        )

    def start_validate(self, user_id: str, payload: ValidateRequest) -> RunCreatedResponse:
        profile = self.user_repo.get_profile(user_id)
        if profile is None:
            raise NotFoundError("Profile not found")

        settings = get_settings()
        structured_data = {
            "target_user": payload.target_user,
            "gate_inputs": {
                "n_sources": payload.n_sources if payload.n_sources is not None else 0,
                "n_platforms": payload.n_platforms if payload.n_platforms is not None else 0,
                "estimated_hours": payload.estimated_hours or 0.0,
                "risk_blocker": payload.risk_blocker,
                "duplicate_product": payload.duplicate_product,
            },
            "scores": [s.model_dump() for s in payload.scores] if payload.scores else [],
        }

        idea, version = self.idea_repo.create_idea_with_version(
            user_id=user_id,
            title=payload.title,
            source="own",
            text=payload.description,
            structured_data=structured_data,
        )
        run = self.run_repo.create_run(
            user_id=user_id,
            idea_id=idea.id,
            workflow_type="validate",
            budget_usd=settings.default_run_budget_usd,
            payload=payload.model_dump(),
        )
        self.run_repo.append_event(
            run,
            agent="intake",
            step="intake",
            message=f"Created idea '{idea.title}' (v1).",
            cost_delta=0.0,
        )

        # Clarifying question only when missing info affects a hard gate (estimated_hours)
        if payload.estimated_hours is None:
            self.run_repo.update_run_state(
                run,
                status="awaiting_answer",
                current_step="clarify",
                pending_question=(
                    "Approximately how many engineering hours will your MVP take? "
                    "(Needed for the Feasibility hard gate)"
                ),
            )
            return RunCreatedResponse(
                run_id=run.id,
                idea_id=idea.id,
                workflow_type=run.workflow_type,
                status=run.status,
            )

        if payload.scores is not None:
            self._finalize_validation_verdict(
                run=run,
                idea=idea,
                version=version,
                profile=profile,
                scores=payload.scores,
                n_sources=payload.n_sources or 0,
                n_platforms=payload.n_platforms or 0,
                estimated_hours=payload.estimated_hours,
                risk_blocker=payload.risk_blocker,
                duplicate_product=payload.duplicate_product,
            )
        elif settings.llm_api_key:
            orch = run_validate_workflow(
                self.db,
                run_id=run.id,
                idea_id=idea.id,
                version=version.version,
                title=payload.title,
                description=payload.description,
                profile=to_profile_out(profile),
                estimated_hours=payload.estimated_hours,
                budget_usd=run.budget_usd,
            )
            if orch.verdict is not None:
                self.idea_repo.save_verdict(
                    version_id=version.id, run_id=run.id, result=orch.verdict
                )
            self.run_repo.append_event(
                run,
                agent="orchestrator",
                step="card",
                message=f"Multi-agent validation finished ({orch.status}).",
                cost_delta=orch.total_cost_usd,
            )
            self.run_repo.update_run_state(
                run,
                status=orch.status,
                current_step="card" if orch.status == "completed" else "approval",
                pending_approval_action=orch.pending_approval_action,
                pending_approval_cost_usd=orch.pending_approval_cost_usd,
            )

        return RunCreatedResponse(
            run_id=run.id,
            idea_id=idea.id,
            workflow_type=run.workflow_type,
            status=run.status,
        )

    def _finalize_validation_verdict(
        self,
        *,
        run: Run,
        idea: Idea,
        version: IdeaVersion,
        profile: Profile,
        scores: list[DimensionScoreSchema],
        n_sources: int,
        n_platforms: int,
        estimated_hours: float,
        risk_blocker: str | None,
        duplicate_product: str | None,
    ) -> VerdictResponse:
        t0 = time.perf_counter()
        cfg = load_verdict_config(get_settings().verdict_config_path)
        cache_key = build_verdict_cache_key(
            idea_id=idea.id,
            version=version.version,
            profile_version=profile.version,
            rubric_version=cfg.rubric_bundle_version,
            config_version=cfg.engine_version,
        )
        cached, hit = self.cache.get_json(cache_key)
        if cached is not None and hit:
            verdict_resp = VerdictResponse(**cached)
            verdict_resp.cache_hit = True
        else:
            available_hours = (
                profile.hours_per_week * profile.weeks_available * profile.team_size
            )
            req = VerdictRequest(
                idea_id=idea.id,
                version=version.version,
                run_id=run.id,
                goal=GoalType(profile.goal),
                scores=scores,
                gate_inputs=GateInputs(
                    n_sources=n_sources,
                    n_platforms=n_platforms,
                    estimated_hours=estimated_hours,
                    available_hours=available_hours,
                    risk_blocker=risk_blocker,
                    duplicate_product=duplicate_product,
                ),
            )
            verdict_resp = compute_verdict(req, config=cfg)
            self.cache.set_json(cache_key, verdict_resp.model_dump(mode="json"))

        self.idea_repo.save_verdict(version_id=version.id, run_id=run.id, result=verdict_resp)
        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        self.run_repo.append_event(
            run,
            agent="verdict_engine",
            step="verdict",
            message=f"Verdict={verdict_resp.verdict.value} ({verdict_resp.stability.value}).",
        )
        self.run_repo.update_run_state(
            run,
            status="completed",
            current_step="card",
            latency_ms=latency_ms,
        )
        return verdict_resp

    def answer_run(
        self,
        user_id: str,
        run_id: str,
        payload: AnswerRequest,
    ) -> RunStatusResponse:
        run = self.run_repo.get_run_for_user(run_id, user_id)
        if run is None:
            raise NotFoundError("Run not found")
        if run.status != "awaiting_answer":
            raise AppError(f"Run is not awaiting an answer (status={run.status})")

        try:
            estimated_hours = float(payload.answer.strip().rstrip("hH"))
        except ValueError as exc:
            raise AppError("Please answer with a numeric hour estimate (e.g. '60')") from exc

        self.run_repo.append_event(
            run,
            agent="intake",
            step="clarify",
            message=f"User clarified estimated_hours={estimated_hours:.1f}h.",
        )

        profile = self.user_repo.get_profile(user_id)
        if run.idea_id and profile is not None:
            latest_ver = self.idea_repo.get_latest_version(run.idea_id)
            idea = self.idea_repo.get_idea_for_user(run.idea_id, user_id)
            if latest_ver is not None and idea is not None:
                structured = dict(latest_ver.structured_data or {})
                gate_raw = dict(structured.get("gate_inputs", {}))
                gate_raw["estimated_hours"] = estimated_hours
                structured["gate_inputs"] = gate_raw
                latest_ver.structured_data = structured
                self.db.commit()

                raw_scores = structured.get("scores") or []
                if len(raw_scores) == 6:
                    scores = [DimensionScoreSchema(**s) for s in raw_scores]
                    self._finalize_validation_verdict(
                        run=run,
                        idea=idea,
                        version=latest_ver,
                        profile=profile,
                        scores=scores,
                        n_sources=int(gate_raw.get("n_sources", 0)),
                        n_platforms=int(gate_raw.get("n_platforms", 0)),
                        estimated_hours=estimated_hours,
                        risk_blocker=gate_raw.get("risk_blocker"),
                        duplicate_product=gate_raw.get("duplicate_product"),
                    )
                    return self.get_run_status(user_id, run.id)

        self.run_repo.update_run_state(run, status="running", current_step="evidence")
        return self.get_run_status(user_id, run.id)

    def approve_run(
        self,
        user_id: str,
        run_id: str,
        payload: ApproveRequest,
    ) -> RunStatusResponse:
        run = self.run_repo.get_run_for_user(run_id, user_id)
        if run is None:
            raise NotFoundError("Run not found")

        self.run_repo.record_approval(
            run_id=run.id,
            action=payload.action,
            estimated_cost_usd=run.pending_approval_cost_usd or 0.0,
            decision=payload.decision,
        )
        new_status = "running" if payload.decision == "approve" else "completed"
        self.run_repo.append_event(
            run,
            agent="critic",
            step="approval",
            message=f"User {payload.decision}d action '{payload.action}'.",
        )
        self.run_repo.update_run_state(
            run,
            status=new_status,
            current_step="evidence" if new_status == "running" else "stopped_at_budget",
        )
        return self.get_run_status(user_id, run.id)

    def get_run_status(self, user_id: str, run_id: str) -> RunStatusResponse:
        run = self.run_repo.get_run_for_user(run_id, user_id)
        if run is None:
            raise NotFoundError("Run not found")

        verdict_resp: VerdictResponse | None = None
        if run.idea_id:
            latest_ver = self.idea_repo.get_latest_version(run.idea_id)
            if latest_ver and latest_ver.verdicts:
                verdict_resp = verdict_model_to_schema(
                    latest_ver.verdicts[-1],
                    run.idea_id,
                    latest_ver.version,
                )

        return RunStatusResponse(
            run_id=run.id,
            user_id=run.user_id,
            idea_id=run.idea_id,
            workflow_type=run.workflow_type,
            status=run.status,
            current_step=run.current_step,
            budget_usd=run.budget_usd,
            cost_usd=run.cost_usd,
            pending_question=run.pending_question,
            pending_approval_action=run.pending_approval_action,
            pending_approval_cost_usd=run.pending_approval_cost_usd,
            verdict=verdict_resp,
            created_at=run.created_at,
            updated_at=run.updated_at,
        )

    def get_metrics(self) -> MetricsResponse:
        snap = self.run_repo.get_metrics_snapshot()
        return MetricsResponse(
            runs_total=snap["runs_total"],
            verdicts_total=snap["verdicts_total"],
            cache_hits=self.cache.hits,
            cache_misses=self.cache.misses,
            total_cost_usd=snap["total_cost_usd"],
            avg_latency_ms=snap["avg_latency_ms"],
            verdict_distribution=snap["verdict_distribution"],
        )


def make_default_scores() -> list[DimensionScoreSchema]:
    """Helper only for tests/internal schema completeness checks."""
    return [
        DimensionScoreSchema(dimension=d, score=3.0, confidence=0.7, evidence_ids=[])
        for d in DimensionName
    ]
