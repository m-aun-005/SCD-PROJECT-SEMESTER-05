import time
from typing import Any

from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from services.common.cache import CacheClient, build_verdict_cache_key, get_cache_client
from services.common.clients import ServiceClients
from services.common.config import get_settings
from services.common.exceptions import AppError, NotFoundError
from services.common.models import Idea, IdeaVersion, Profile, Run
from services.common.schemas.idea_run import (
    ACTION_SCOUT_ON_DEMAND,
    AnswerRequest,
    ApproveRequest,
    DiscoverRequest,
    DiscoverResultItem,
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
from services.gateway.repositories.conversation_repo import ConversationRepository
from services.gateway.repositories.idea_repo import IdeaRepository
from services.gateway.repositories.run_repo import RunRepository
from services.gateway.repositories.user_repo import UserRepository
from services.gateway.services.dispatcher import dispatch_run
from services.gateway.services.idea_service import verdict_model_to_schema
from services.verdict.config_loader import load_verdict_config

HOURS_QUESTION = (
    "Approximately how many engineering hours will your MVP take? "
    "(Needed for the Feasibility hard gate)"
)


def _parse_hours(answer: str) -> float:
    try:
        value = float(answer.strip().lower().rstrip("hours").rstrip("h").strip())
    except ValueError as exc:
        raise AppError("Please answer with a numeric hour estimate (e.g. '60')") from exc
    if value <= 0:
        raise AppError("The hour estimate must be greater than zero")
    return value


class RunService:
    def __init__(
        self,
        db: Session,
        cache: CacheClient | None = None,
        background: BackgroundTasks | None = None,
    ) -> None:
        self.db = db
        self.run_repo = RunRepository(db)
        self.idea_repo = IdeaRepository(db)
        self.chat = ConversationRepository(db)
        self.user_repo = UserRepository(db)
        self.cache = cache or get_cache_client()
        self.background = background

    # ---- start runs ----------------------------------------------------------------------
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
            status="queued",
        )
        self.run_repo.append_event(
            run,
            agent="orchestrator",
            step="queued",
            message=(
                f"Discover queued for goal={profile.goal}, niche={payload.niche or 'general'}."
            ),
        )
        dispatch_run(run.id, self.background)
        return RunCreatedResponse(
            run_id=run.id, idea_id=None, workflow_type=run.workflow_type, status=run.status
        )

    def start_validate(self, user_id: str, payload: ValidateRequest) -> RunCreatedResponse:
        profile = self.user_repo.get_profile(user_id)
        if profile is None:
            raise NotFoundError("Profile not found")

        settings = get_settings()
        manual = payload.scores is not None
        structured_data: dict[str, Any] = {"target_user": payload.target_user}
        if manual:
            # Manual mode: the caller supplies the six scores (UI demos, tests). Agents are
            # skipped and only M11 runs, so it works with no language model at all.
            structured_data["gate_inputs"] = {
                "n_sources": payload.n_sources or 0,
                "n_platforms": payload.n_platforms or 0,
                "estimated_hours": payload.estimated_hours or 0.0,
                "risk_blocker": payload.risk_blocker,
                "duplicate_product": payload.duplicate_product,
            }
            structured_data["scores"] = [s.model_dump() for s in payload.scores or []]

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
            payload={
                **payload.model_dump(mode="json"),
                "mode": "manual" if manual else "agents",
                "version": version.version,
            },
            status="running" if manual else "queued",
        )
        self.run_repo.append_event(
            run, agent="intake", step="intake", message=f"Created idea '{idea.title}' (v1)."
        )
        self.chat.add_turn(
            idea.id, role="user", kind="idea", text=payload.description, run_id=run.id
        )

        if not manual:
            dispatch_run(run.id, self.background)
            return RunCreatedResponse(
                run_id=run.id, idea_id=idea.id, workflow_type=run.workflow_type, status=run.status
            )

        if payload.estimated_hours is None:
            self.run_repo.update_payload(run, {"pending_question_key": "estimated_hours"})
            self.run_repo.update_run_state(
                run,
                status="awaiting_answer",
                current_step="clarify",
                pending_question=HOURS_QUESTION,
            )
        else:
            self._finalize_manual_verdict(
                run=run, idea=idea, version=version, profile=profile, scores=payload.scores or []
            )
        return RunCreatedResponse(
            run_id=run.id, idea_id=idea.id, workflow_type=run.workflow_type, status=run.status
        )

    # ---- manual (scores supplied) path ---------------------------------------------------
    def _finalize_manual_verdict(
        self,
        *,
        run: Run,
        idea: Idea,
        version: IdeaVersion,
        profile: Profile,
        scores: list[DimensionScoreSchema],
    ) -> VerdictResponse:
        t0 = time.perf_counter()
        cfg = load_verdict_config(get_settings().verdict_config_path)
        gate_raw = dict((version.structured_data or {}).get("gate_inputs", {}))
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
            req = VerdictRequest(
                idea_id=idea.id,
                version=version.version,
                run_id=run.id,
                goal=GoalType(profile.goal),
                scores=scores,
                gate_inputs=GateInputs(
                    n_sources=int(gate_raw.get("n_sources", 0)),
                    n_platforms=int(gate_raw.get("n_platforms", 0)),
                    estimated_hours=float(gate_raw.get("estimated_hours", 0.0)),
                    available_hours=(
                        profile.hours_per_week * profile.weeks_available * profile.team_size
                    ),
                    risk_blocker=gate_raw.get("risk_blocker"),
                    duplicate_product=gate_raw.get("duplicate_product"),
                ),
            )
            verdict_resp = ServiceClients(self.db).compute_verdict(req)
            self.cache.set_json(cache_key, verdict_resp.model_dump(mode="json"))

        self.idea_repo.save_verdict(version_id=version.id, run_id=run.id, result=verdict_resp)
        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        self.run_repo.append_event(
            run,
            agent="verdict_engine",
            step="verdict",
            message=(
                f"Verdict={verdict_resp.verdict.value} ({verdict_resp.stability.value})"
                + (" [cache hit]" if verdict_resp.cache_hit else "")
                + "."
            ),
        )
        self.run_repo.update_run_state(
            run, status="completed", current_step="card", latency_ms=latency_ms
        )
        return verdict_resp

    # ---- resume: answer / approve --------------------------------------------------------
    def answer_run(self, user_id: str, run_id: str, payload: AnswerRequest) -> RunStatusResponse:
        run = self.run_repo.get_run_for_user(run_id, user_id)
        if run is None:
            raise NotFoundError("Run not found")
        if run.status != "awaiting_answer":
            raise AppError(f"Run is not awaiting an answer (status={run.status})")

        run_payload = dict(run.payload or {})
        key = str(run_payload.get("pending_question_key") or "estimated_hours")
        if key == "estimated_hours":
            value: Any = _parse_hours(payload.answer)
            shown = f"{value:.1f}h"
        elif key == "target_user":
            value = payload.answer.strip()[:500]
            shown = value
        else:
            raise AppError(f"Unknown clarifying question '{key}'")

        answers = dict(run_payload.get("answers") or {})
        answers[key] = value
        self.run_repo.update_payload(
            run, {key: value, "answers": answers, "pending_question_key": None}
        )
        self.run_repo.append_event(
            run, agent="intake", step="clarify", message=f"User answered {key} = {shown}."
        )
        if run.idea_id:
            self.chat.add_turn(
                run.idea_id, role="user", kind="answer", text=payload.answer.strip(), run_id=run.id
            )

        if run_payload.get("mode") == "manual":
            return self._resume_manual(run, user_id, key, value)

        self.run_repo.update_run_state(run, status="queued", current_step="evidence")
        dispatch_run(run.id, self.background)
        return self.get_run_status(user_id, run.id)

    def _resume_manual(self, run: Run, user_id: str, key: str, value: Any) -> RunStatusResponse:
        profile = self.user_repo.get_profile(user_id)
        idea = self.idea_repo.get_idea_for_user(run.idea_id or "", user_id)
        version = self.idea_repo.get_latest_version(run.idea_id or "")
        if profile is None or idea is None or version is None:
            raise NotFoundError("Idea version or profile not found")
        structured = dict(version.structured_data or {})
        if key == "estimated_hours":
            gate_raw = dict(structured.get("gate_inputs", {}))
            gate_raw["estimated_hours"] = value
            self.idea_repo.merge_structured_data(version, {"gate_inputs": gate_raw})
        raw_scores = structured.get("scores") or []
        if len(raw_scores) == 6:
            self._finalize_manual_verdict(
                run=run,
                idea=idea,
                version=version,
                profile=profile,
                scores=[DimensionScoreSchema(**s) for s in raw_scores],
            )
        return self.get_run_status(user_id, run.id)

    def approve_run(self, user_id: str, run_id: str, payload: ApproveRequest) -> RunStatusResponse:
        run = self.run_repo.get_run_for_user(run_id, user_id)
        if run is None:
            raise NotFoundError("Run not found")
        if run.status != "awaiting_approval":
            raise AppError(f"Run is not awaiting approval (status={run.status})")

        action = run.pending_approval_action or payload.action
        est_cost = run.pending_approval_cost_usd or 0.0
        self.run_repo.record_approval(
            run_id=run.id, action=action, estimated_cost_usd=est_cost, decision=payload.decision
        )
        self.run_repo.append_event(
            run,
            agent="critic",
            step="approval",
            message=f"User {payload.decision}d '{action}' (est. ${est_cost:.4f}).",
        )
        if run.idea_id:
            self.chat.add_turn(
                run.idea_id,
                role="user",
                kind="approval",
                text="Approve" if payload.decision == "approve" else "Decline",
                run_id=run.id,
            )
        if payload.decision == "decline" and action == ACTION_SCOUT_ON_DEMAND:
            # Live scouting is optional: declining it continues with the current evidence
            declined = list(dict(run.payload or {}).get("declined_actions") or [])
            if action not in declined:
                declined.append(action)
            self.run_repo.update_payload(run, {"declined_actions": declined})
            self.run_repo.update_run_state(run, status="queued", current_step="approval")
            dispatch_run(run.id, self.background)
            return self.get_run_status(user_id, run.id)
        if payload.decision == "decline":
            self.run_repo.update_run_state(run, status="stopped", current_step="stopped_at_budget")
            return self.get_run_status(user_id, run.id)

        approved = list(dict(run.payload or {}).get("approved_actions") or [])
        if action not in approved:
            approved.append(action)
        self.run_repo.update_payload(run, {"approved_actions": approved})
        # The user accepted the stated cost: raise the budget by it so later steps can run.
        run.budget_usd = round(max(run.budget_usd, run.cost_usd) + est_cost, 6)
        self.run_repo.update_run_state(run, status="queued", current_step="approval")
        dispatch_run(run.id, self.background)
        return self.get_run_status(user_id, run.id)

    # ---- read ----------------------------------------------------------------------------
    def get_run_status(self, user_id: str, run_id: str) -> RunStatusResponse:
        run = self.run_repo.get_run_for_user(run_id, user_id)
        if run is None:
            raise NotFoundError("Run not found")
        self.db.refresh(run)

        verdict_resp: VerdictResponse | None = None
        if run.idea_id:
            payload_version = (run.payload or {}).get("version")
            ver = (
                self.idea_repo.get_version(run.idea_id, int(payload_version))
                if payload_version
                else self.idea_repo.get_latest_version(run.idea_id)
            )
            if ver and ver.verdicts:
                verdict_resp = verdict_model_to_schema(ver.verdicts[-1], run.idea_id, ver.version)

        payload = dict(run.payload or {})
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
            pending_question_key=payload.get("pending_question_key"),
            pending_approval_action=run.pending_approval_action,
            pending_approval_cost_usd=run.pending_approval_cost_usd,
            verdict=verdict_resp,
            results=[DiscoverResultItem(**r) for r in payload.get("results") or []],
            error=payload.get("error"),
            created_at=run.created_at,
            updated_at=run.updated_at,
        )

    def get_metrics(self) -> MetricsResponse:
        snap = self.run_repo.get_metrics_snapshot()
        cache_hits, cache_misses = self.cache.stats()
        return MetricsResponse(
            runs_total=snap["runs_total"],
            verdicts_total=snap["verdicts_total"],
            cache_hits=cache_hits,
            cache_misses=cache_misses,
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
