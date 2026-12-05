from typing import Any

from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from services.common.clients import ServiceClients
from services.common.config import get_settings
from services.common.exceptions import AppError, NotFoundError
from services.common.models import IdeaVersion, Profile, Verdict
from services.common.schemas.idea_run import (
    CompareResponse,
    ConversationResponse,
    IdeaSummary,
    IdeaVersionResponse,
)
from services.common.schemas.profile import GoalType
from services.common.schemas.verdict import (
    ChallengeObjection,
    ChallengeRequest,
    ChallengeResponse,
    ClaimCheckOut,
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
from services.critic.guardrails import ClaimInput
from services.gateway.repositories.conversation_repo import ConversationRepository
from services.gateway.repositories.idea_repo import IdeaRepository
from services.gateway.repositories.run_repo import RunRepository
from services.gateway.repositories.user_repo import UserRepository
from services.gateway.services.dispatcher import dispatch_run

PROFILE_EVIDENCE_DIMENSIONS = frozenset({DimensionName.FEASIBILITY, DimensionName.LEARNING})


def llm_available_for_runs() -> bool:
    """Same rule as the orchestrator: agents only run when some model is configured."""
    s = get_settings()
    if s.uses_http_services:
        return bool(s.llm_api_key) or s.use_scoring_model
    from services.orchestrator.executor import llm_available

    return llm_available()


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
        self.db = db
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
    ) -> ChallengeResponse:
        """U8: the critic (M12) re-checks claims against evidence that exists in the KB.

        * ``claim_dimension``: the card's claim for that dimension is defended when it cites at
          least one real evidence id; otherwise it is removed (the dimension abstains).
        * ``objections``: counter-claims are accepted only when they cite real evidence; accepted
          ones lower the score by the fixed challenge rule in M11.
        A new version is created only when something changed.
        """
        idea = self.idea_repo.get_idea_for_user(idea_id, user_id)
        if idea is None:
            raise NotFoundError("Idea not found")
        latest_ver = self.idea_repo.get_latest_version(idea.id)
        profile = self.user_repo.get_profile(user_id)
        if latest_ver is None or profile is None:
            raise NotFoundError("Idea version or profile not found")

        req = self._build_verdict_request_from_version(idea.id, latest_ver, profile)
        clients = ServiceClients(self.db)
        checks: list[ClaimCheckOut] = []
        changed = False

        if payload.claim_dimension is not None:
            target = next(s for s in req.scores if s.dimension == payload.claim_dimension)
            allow_profile = target.dimension in PROFILE_EVIDENCE_DIMENSIONS
            real_ids = clients.existing_evidence_ids(target.evidence_ids)
            result = clients.check_claims(
                [ClaimInput(claim=target.reason or target.dimension.value,
                            evidence_ids=target.evidence_ids)],
                valid_evidence_ids=real_ids,
                allow_profile_ids=allow_profile,
            )[0]
            if result.supported:
                action, reason = "defended", result.reason
            else:
                action = "removed"
                reason = "Claim removed: none of its evidence ids exist in the knowledge base."
                target.score = 0.0
                target.confidence = 0.0
                target.evidence_ids = []
                target.reason = f"Removed by critic after challenge. Was: {target.reason}"
                target.model = "abstained"
                changed = True
            checks.append(
                ClaimCheckOut(
                    target="claim",
                    dimension=target.dimension,
                    claim=result.claim,
                    supported=result.supported,
                    action=action,
                    valid_evidence_ids=result.valid_evidence_ids,
                    rejected_evidence_ids=result.rejected_evidence_ids,
                    reason=reason,
                )
            )

        accepted: list[ChallengeObjection] = []
        if payload.objections:
            cited = [eid for o in payload.objections for eid in o.evidence_ids]
            real_ids = clients.existing_evidence_ids(cited)
            results = clients.check_claims(
                [
                    ClaimInput(claim=o.claim, evidence_ids=o.evidence_ids)
                    for o in payload.objections
                ],
                valid_evidence_ids=real_ids,
                allow_profile_ids=True,
            )
            for obj, res in zip(payload.objections, results, strict=True):
                if res.supported:
                    accepted.append(
                        ChallengeObjection(
                            dimension=obj.dimension,
                            claim=obj.claim,
                            evidence_ids=res.valid_evidence_ids,
                            critic_accepted=True,
                        )
                    )
                    changed = True
                checks.append(
                    ClaimCheckOut(
                        target="objection",
                        dimension=obj.dimension,
                        claim=obj.claim,
                        supported=res.supported,
                        action="accepted" if res.supported else "discarded",
                        valid_evidence_ids=res.valid_evidence_ids,
                        rejected_evidence_ids=res.rejected_evidence_ids,
                        reason=res.reason,
                    )
                )

        chat = ConversationRepository(self.db)
        asked = [
            f"Challenge the {payload.claim_dimension.value.replace('_', ' ')} claim"
        ] if payload.claim_dimension is not None else []
        asked += [f"Objection: {o.claim}" for o in payload.objections or []]
        chat.add_turn(idea.id, role="user", kind="challenge", text="\n".join(asked))
        chat.add_turn(
            idea.id,
            role="agent",
            kind="challenge_result",
            text="\n".join(f"{c.action.capitalize()}: {c.reason}" for c in checks),
        )

        if not changed:
            current = verdict_model_to_schema(
                latest_ver.verdicts[-1], idea.id, latest_ver.version
            )
            return ChallengeResponse(verdict=current, checks=checks, new_version_created=False)

        req.challenge_objections = accepted
        result_verdict = clients.compute_verdict(req)
        new_ver = self.idea_repo.create_next_version(
            idea=idea,
            text=latest_ver.text,
            structured_data={
                **dict(latest_ver.structured_data or {}),
                "scores": [sc.model_dump(mode="json") for sc in result_verdict.scores],
                "challenge": [c.model_dump(mode="json") for c in checks],
            },
        )
        result_verdict.version = new_ver.version
        self.idea_repo.save_verdict(
            version_id=new_ver.id, run_id=req.run_id, result=result_verdict
        )
        return ChallengeResponse(verdict=result_verdict, checks=checks, new_version_created=True)

    def _chat_whatif(
        self, idea_id: str, change: str, projected: VerdictResponse, run_id: str | None
    ) -> None:
        chat = ConversationRepository(self.db)
        chat.add_turn(
            idea_id, role="user", kind="whatif", text=f"Apply change: {change}", run_id=run_id
        )
        chat.add_turn(
            idea_id,
            role="agent",
            kind="projection",
            text=f"Version {projected.version} saved. {projected.summary_reason}",
            run_id=run_id,
        )

    def get_conversation(self, user_id: str, idea_id: str) -> ConversationResponse:
        """M1: the saved chat for one of the user's ideas."""
        idea = self.idea_repo.get_idea_for_user(idea_id, user_id)
        if idea is None:
            raise NotFoundError("Idea not found")
        saved = ConversationRepository(self.db).get_for_idea(idea.id)
        latest = self.idea_repo.get_latest_version(idea.id)
        verdict = (
            verdict_model_to_schema(latest.verdicts[-1], idea.id, latest.version)
            if latest and latest.verdicts
            else None
        )
        return ConversationResponse(
            idea_id=idea.id,
            title=idea.title,
            run_id=saved.run_id if saved else None,
            turns=saved.turns if saved else [],
            verdict=verdict,
        )

    def whatif_idea(
        self,
        user_id: str,
        idea_id: str,
        dimension: DimensionName | None = None,
        delta: float | None = None,
        apply: bool = False,
        background: BackgroundTasks | None = None,
    ) -> VerdictResponse:
        """U7: what would make this GO. Applying a change creates version N+1.

        The engine's projected verdict is stored right away. When a language model is
        configured, a re-score run is also started on the new version (scorers + M11 re-run on
        the changed idea text); its id is returned as ``run_id`` and its verdict replaces the
        projection when it completes.
        """
        idea = self.idea_repo.get_idea_for_user(idea_id, user_id)
        if idea is None:
            raise NotFoundError("Idea not found")
        latest_ver = self.idea_repo.get_latest_version(idea.id)
        profile = self.user_repo.get_profile(user_id)
        if latest_ver is None or profile is None:
            raise NotFoundError("Idea version or profile not found")

        req = self._build_verdict_request_from_version(idea.id, latest_ver, profile)
        clients = ServiceClients(self.db)
        if apply and (dimension is None or delta is None):
            # No explicit change: apply the engine's smallest change that flips to GO
            options = clients.what_if(req).candidates
            if not options:
                raise AppError("No single change makes this idea GO; nothing to apply")
            dimension, delta = options[0].dimension, options[0].delta
        whatif = clients.what_if(req, dimension=dimension, delta=delta)

        if not apply or whatif.applied is None or dimension is None or delta is None:
            return whatif.applied or whatif.baseline

        change_text = next(
            (o.change for o in whatif.candidates if o.dimension == dimension),
            f"Raise {dimension.value} by {delta:+.1f}",
        )
        new_ver = self.idea_repo.create_next_version(
            idea=idea,
            text=f"{latest_ver.text}\n[Change applied: {change_text}]",
            structured_data={
                **dict(latest_ver.structured_data or {}),
                "whatif_applied": {
                    "dimension": str(dimension),
                    "delta": delta,
                    "change": change_text,
                    "from_version": latest_ver.version,
                },
            },
        )
        applied_res = whatif.applied
        applied_res.version = new_ver.version
        applied_res.summary_reason = f"Projected by M11 after: {change_text}. " + (
            applied_res.summary_reason
        )

        if llm_available_for_runs():
            gate_raw = dict((latest_ver.structured_data or {}).get("gate_inputs", {}))
            # "Re-run only what changed": hand over the old scores and evidence
            runs = RunRepository(self.db)
            previous_run = runs.get_run(latest_ver.verdicts[-1].run_id or "")
            checkpoint = (
                (previous_run.payload or {}).get("checkpoint_hits") if previous_run else None
            )
            run = runs.create_run(
                user_id=user_id,
                idea_id=idea.id,
                workflow_type="validate",
                budget_usd=get_settings().default_run_budget_usd,
                payload={
                    "mode": "agents",
                    "rescore": True,
                    "version": new_ver.version,
                    "target_user": (latest_ver.structured_data or {}).get("target_user", ""),
                    "estimated_hours": gate_raw.get("estimated_hours"),
                    "rescore_dimension": dimension.value,
                    "previous_scores": [sc.model_dump(mode="json") for sc in req.scores],
                    "previous_gate_inputs": gate_raw,
                    **({"checkpoint_hits": checkpoint} if checkpoint else {}),
                },
                status="queued",
            )
            applied_res.run_id = run.id
            self.idea_repo.save_verdict(version_id=new_ver.id, run_id=run.id, result=applied_res)
            self._chat_whatif(idea.id, change_text, applied_res, run.id)
            dispatch_run(run.id, background)
        else:
            self.idea_repo.save_verdict(
                version_id=new_ver.id, run_id=req.run_id, result=applied_res
            )
            self._chat_whatif(idea.id, change_text, applied_res, None)
        return applied_res
