"""Executes a stored run (Discover or Validate) and persists everything it produces.

Used in two places so the same code runs in every deployment shape:
* ``SERVICE_MODE=inprocess``: the gateway runs it as a background task.
* ``SERVICE_MODE=http``: the gateway POSTs ``/execute/{run_id}`` to the M3 orchestrator
  container, which runs it here. Both share the M2 Postgres database.

A run can pause (clarifying question, budget approval) and be resumed later: the executor reads
the answers / approvals stored in ``run.payload`` and re-runs only what changed (retrieved evidence
is checkpointed in the payload and reused).
"""

import hashlib
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.common.cache import (
    build_agent_verdict_key,
    build_verdict_cache_key,
    get_cache_client,
)
from services.common.clients import ServiceClients, kbhit_from_dict, kbhit_to_dict
from services.common.config import get_settings
from services.common.database import get_session_factory
from services.common.llm.client import LLMClient, prompt_bundle_label
from services.common.models import Profile, Run
from services.common.schemas.idea_run import PAUSED_STATUSES, TERMINAL_STATUSES
from services.common.schemas.profile import ComputeType, GoalType, StudentProfileOut
from services.common.schemas.verdict import (
    DimensionName,
    DimensionScoreSchema,
    GateInputs,
    VerdictResponse,
)
from services.gateway.repositories.idea_repo import IdeaRepository
from services.gateway.repositories.run_repo import RunRepository
from services.kb.retrieval import kb_stamp
from services.orchestrator.workflow import (
    OrchestratorResult,
    record_cache_hit,
    run_discover_workflow,
    run_validate_workflow,
)
from services.verdict.config_loader import load_verdict_config

logger = logging.getLogger(__name__)


LLMFactory = Callable[[], LLMClient]
_llm_factory: LLMFactory | None = None


def set_llm_factory(factory: LLMFactory | None) -> None:
    """Override how agents get their LLM (tests and the eval harness inject replay clients)."""
    global _llm_factory
    _llm_factory = factory


def llm_available() -> bool:
    s = get_settings()
    return _llm_factory is not None or bool(s.llm_api_key) or s.use_scoring_model


def _make_llm() -> LLMClient:
    return _llm_factory() if _llm_factory is not None else LLMClient()


def _profile_out(profile: Profile) -> StudentProfileOut:
    return StudentProfileOut(
        user_id=profile.user_id,
        skills=list(profile.skills or []),
        hours_per_week=profile.hours_per_week,
        weeks_available=profile.weeks_available,
        team_size=profile.team_size,
        compute=ComputeType(profile.compute),
        goal=GoalType(profile.goal),
        interests=list(profile.interests or []),
        version=profile.version,
        updated_at=profile.updated_at,
    )


class RunExecutor:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.runs = RunRepository(db)
        self.ideas = IdeaRepository(db)
        self.clients = ServiceClients(db)

    # ---- entry point ---------------------------------------------------------------------
    def execute(self, run_id: str) -> None:
        run = self.runs.get_run(run_id)
        if run is None:
            logger.warning("execute_run: run %s not found", run_id)
            return
        if run.status in TERMINAL_STATUSES or run.status in PAUSED_STATUSES:
            logger.info("execute_run: run %s is %s; nothing to do", run_id, run.status)
            return
        profile = self._profile_by_user(run.user_id)
        if profile is None:
            self._fail(run, "Profile not found for this run.")
            return
        if not llm_available():
            self._fail(
                run,
                "No language model configured: set LLM_API_KEY (hosted) or enable "
                "USE_SCORING_MODEL with the M10 scorer. The verdict is never guessed.",
            )
            return

        self.runs.update_run_state(run, status="running", current_step=run.current_step)
        t0 = time.perf_counter()
        try:
            if run.workflow_type == "discover":
                self._execute_discover(run, profile)
            else:
                self._execute_validate(run, profile)
        except Exception as exc:  # a run must never be left 'running' forever
            logger.exception("Run %s failed", run_id)
            self.db.rollback()
            failed = self.runs.get_run(run_id)
            if failed is not None:
                self._fail(failed, f"Run failed: {exc}")
            return
        finished = self.runs.get_run(run_id)
        if finished is not None and finished.trace_index is not None:
            finished.trace_index.latency_ms += max(1, int((time.perf_counter() - t0) * 1000))
            self.db.commit()

    def _profile_by_user(self, user_id: str) -> Profile | None:
        return self.db.scalar(select(Profile).where(Profile.user_id == user_id))

    # ---- helpers -------------------------------------------------------------------------
    def _sink(self, run: Run) -> Callable[[str, str, str, float], None]:
        def on_event(agent: str, step: str, message: str, cost: float) -> None:
            self.runs.append_event(run, agent=agent, step=step, message=message, cost_delta=cost)

        return on_event

    def _fail(self, run: Run, message: str) -> None:
        self.runs.update_payload(run, {"error": message})
        self.runs.append_event(run, agent="orchestrator", step="failed", message=message)
        self.runs.update_run_state(run, status="failed", current_step="failed")

    def _apply_pause_or_fail(self, run: Run, result: OrchestratorResult) -> bool:
        """Persist a paused/failed outcome. Returns True when the run is not completed."""
        self.runs.set_cost(run, result.total_cost_usd)
        if result.status == "awaiting_answer":
            self.runs.update_payload(run, {"pending_question_key": result.pending_question_key})
            self.runs.update_run_state(
                run,
                status="awaiting_answer",
                current_step="clarify",
                pending_question=result.pending_question,
            )
            return True
        if result.status == "awaiting_approval":
            self.runs.update_run_state(
                run,
                status="awaiting_approval",
                current_step="approval",
                pending_approval_action=result.pending_approval_action,
                pending_approval_cost_usd=result.pending_approval_cost_usd,
            )
            return True
        if result.status == "failed":
            self._fail(run, result.error or "Workflow failed")
            return True
        return False

    def _cache_verdict(
        self, idea_id: str, version: int, profile: Profile, verdict: VerdictResponse
    ) -> None:
        key = build_verdict_cache_key(
            idea_id=idea_id,
            version=version,
            profile_version=profile.version,
            rubric_version=verdict.versions.rubrics,
            config_version=verdict.versions.engine,
        )
        get_cache_client().set_json(key, verdict.model_dump(mode="json"))

    def _agent_cache_key(
        self, run: Run, profile: Profile, title: str, text: str, payload: dict[str, Any]
    ) -> str | None:
        """Key for a whole agent run; None when this run must not be served from the cache."""
        hours = payload.get("estimated_hours")
        if hours is None or payload.get("rescore") or payload.get("declined_actions"):
            return None
        settings = get_settings()
        cfg = load_verdict_config(settings.verdict_config_path)
        rules = Path(settings.verdict_config_path)
        return build_agent_verdict_key(
            user_id=run.user_id,
            profile_version=profile.version,
            rubric_version=cfg.rubric_bundle_version,
            engine=cfg.engine_version,
            rules=hashlib.sha256(rules.read_bytes()).hexdigest() if rules.exists() else "",
            prompts=prompt_bundle_label(),
            model=[settings.llm_model, settings.use_scoring_model, os.getenv("M10_MODEL_NAME")],
            kb=kb_stamp(self.db),
            database=settings.database_url,
            title=title.strip().lower(),
            text=text.strip().lower(),
            target_user=str(payload.get("target_user") or "").strip().lower(),
            hours=float(hours),
        )

    def _serve_cached_verdict(
        self, run: Run, idea_id: str, version: Any, key: str
    ) -> bool:
        """Finish the run from the cache (no model calls). False on a miss."""
        payload, hit = get_cache_client().get_json(key)
        if not hit or payload is None:
            return False
        verdict = VerdictResponse(**payload["verdict"])
        verdict.idea_id = idea_id
        verdict.version = version.version
        verdict.run_id = run.id
        verdict.cache_hit = True
        record_cache_hit(
            run_id=run.id,
            clients=self.clients,
            on_event=self._sink(run),
            message=(
                f"Cache hit: identical idea, profile, rubrics and knowledge base. "
                f"Verdict {verdict.verdict.value}, no model calls."
            ),
        )
        self.ideas.merge_structured_data(
            version,
            {
                "scores": [s.model_dump(mode="json") for s in verdict.scores],
                "gate_inputs": payload["gate_inputs"],
            },
        )
        self.ideas.save_verdict(version_id=version.id, run_id=run.id, result=verdict)
        self.runs.update_run_state(run, status="completed", current_step="card")
        return True

    @staticmethod
    def _cacheable(verdict: VerdictResponse) -> bool:
        """Don't remember abstentions: a failed model call must be retried next time."""
        return verdict.verdict.value != "INSUFFICIENT_EVIDENCE" and not any(
            s.reason.startswith("Abstained: scorer call failed") for s in verdict.scores
        )

    @staticmethod
    def _gate_inputs_data(gi: GateInputs) -> dict[str, Any]:
        return {
            "n_sources": gi.n_sources,
            "n_platforms": gi.n_platforms,
            "estimated_hours": gi.estimated_hours,
            "risk_blocker": gi.risk_blocker,
            "duplicate_product": gi.duplicate_product,
        }

    # ---- Validate ------------------------------------------------------------------------
    def _execute_validate(self, run: Run, profile: Profile) -> None:
        payload = dict(run.payload or {})
        if not run.idea_id:
            self._fail(run, "Validate run has no idea attached.")
            return
        version_num = payload.get("version")
        version = (
            self.ideas.get_version(run.idea_id, int(version_num))
            if version_num
            else self.ideas.get_latest_version(run.idea_id)
        )
        idea = self.ideas.get_idea(run.idea_id)
        if version is None or idea is None:
            self._fail(run, "Idea version not found.")
            return

        key = self._agent_cache_key(run, profile, idea.title, version.text, payload)
        if key is not None and self._serve_cached_verdict(run, idea.id, version, key):
            return

        previous_scores: list[DimensionScoreSchema] | None = None
        rerun: set[DimensionName] | None = None
        if payload.get("rescore_dimension") and payload.get("previous_scores"):
            previous_scores = [DimensionScoreSchema(**s) for s in payload["previous_scores"]]
            rerun = {DimensionName(payload["rescore_dimension"])}

        cached = payload.get("checkpoint_hits")
        cached_hits = [kbhit_from_dict(h) for h in cached] if isinstance(cached, list) else None
        est_hours = payload.get("estimated_hours")
        result = run_validate_workflow(
            self.db,
            run_id=run.id,
            idea_id=idea.id,
            version=version.version,
            title=idea.title,
            description=version.text,
            profile=_profile_out(profile),
            estimated_hours=float(est_hours) if est_hours is not None else None,
            target_user=str(payload.get("target_user") or ""),
            budget_usd=run.budget_usd,
            llm_client=_make_llm(),
            on_event=self._sink(run),
            approved_actions=set(payload.get("approved_actions") or []),
            cached_hits=cached_hits,
            allow_clarify=not bool(payload.get("rescore")),
            clients=self.clients,
            spent_usd=run.cost_usd,
            declined_actions=set(payload.get("declined_actions") or []),
            previous_scores=previous_scores,
            rerun_dimensions=rerun,
            previous_gate_inputs=payload.get("previous_gate_inputs"),
        )
        if result.evidence_hits:
            self.runs.update_payload(
                run, {"checkpoint_hits": [kbhit_to_dict(h) for h in result.evidence_hits]}
            )
        if self._apply_pause_or_fail(run, result) or result.verdict is None:
            return

        verdict = result.verdict
        updates: dict[str, Any] = {"scores": [s.model_dump(mode="json") for s in verdict.scores]}
        if result.gate_inputs is not None:
            updates["gate_inputs"] = self._gate_inputs_data(result.gate_inputs)
        if payload.get("target_user"):
            updates["target_user"] = payload["target_user"]
        self.ideas.merge_structured_data(version, updates)
        self.ideas.save_verdict(version_id=version.id, run_id=run.id, result=verdict)
        self._cache_verdict(idea.id, version.version, profile, verdict)
        # Key again: on-demand scouting may have added cards during this run
        key = self._agent_cache_key(
            run, profile, idea.title, version.text, dict(run.payload or {})
        )
        if key is not None and result.gate_inputs is not None and self._cacheable(verdict):
            get_cache_client().set_json(
                key,
                {
                    "verdict": verdict.model_dump(mode="json"),
                    "gate_inputs": self._gate_inputs_data(result.gate_inputs),
                },
            )
        self.runs.append_event(
            run, agent="orchestrator", step="card",
            message=f"Verdict card ready for '{idea.title}' v{version.version}.",
        )
        self.runs.update_run_state(run, status="completed", current_step="card")

    # ---- Discover ------------------------------------------------------------------------
    def _execute_discover(self, run: Run, profile: Profile) -> None:
        payload = dict(run.payload or {})
        result = run_discover_workflow(
            self.db,
            run_id=run.id,
            profile=_profile_out(profile),
            niche_wish=payload.get("niche"),
            constraints=payload.get("constraints"),
            max_ideas=int(payload.get("max_ideas") or 5),
            budget_usd=run.budget_usd,
            llm_client=_make_llm(),
            on_event=self._sink(run),
            approved_actions=set(payload.get("approved_actions") or []),
            clients=self.clients,
            spent_usd=run.cost_usd,
        )
        if self._apply_pause_or_fail(run, result):
            return

        ranked: list[dict[str, Any]] = []
        for rank, (proposed, verdict) in enumerate(result.discovered_ideas, start=1):
            gi = result.discovered_gate_inputs.get(verdict.idea_id)
            idea, version = self.ideas.create_idea_with_version(
                user_id=run.user_id,
                title=proposed.title,
                source="generated",
                text=proposed.description,
                structured_data={
                    "target_user": proposed.target_user,
                    "niche": proposed.niche,
                    "gap_evidence_ids": proposed.gap_evidence_ids,
                    "objections": proposed.objections,
                    "discover_run_id": run.id,
                    "gate_inputs": self._gate_inputs_data(gi) if gi else {},
                    "scores": [s.model_dump(mode="json") for s in verdict.scores],
                },
            )
            verdict.idea_id = idea.id
            self.ideas.save_verdict(version_id=version.id, run_id=run.id, result=verdict)
            self._cache_verdict(idea.id, 1, profile, verdict)
            ranked.append(
                {
                    "rank": rank,
                    "idea_id": idea.id,
                    "title": proposed.title,
                    "description": proposed.description,
                    "target_user": proposed.target_user,
                    "niche": proposed.niche,
                    "verdict": verdict.verdict.value,
                    "stability": verdict.stability.value,
                    "score": verdict.score,
                    "confidence": verdict.confidence,
                    "reason": verdict.summary_reason,
                    "gap_evidence_ids": proposed.gap_evidence_ids,
                }
            )
        self.runs.update_payload(run, {"results": ranked})
        self.runs.set_cost(run, result.total_cost_usd)
        self.runs.append_event(
            run, agent="orchestrator", step="result",
            message=f"Discover finished with {len(ranked)} ranked idea(s).",
        )
        self.runs.update_run_state(run, status="completed", current_step="result")


def execute_run(run_id: str) -> None:
    """Run one stored run to its next stop (completed, paused, or failed) with its own session."""
    factory = get_session_factory()
    with factory() as db:
        RunExecutor(db).execute(run_id)
