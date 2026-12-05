"""Clients the orchestrator and gateway use to reach other modules.

``SERVICE_MODE=inprocess`` (default, local dev and tests) calls the module's Python code directly.
``SERVICE_MODE=http`` (Kubernetes / Compose) calls each module's container over the network, so
every module really runs as its own deployable unit:

* M8 Idea agents     -> ``POST {IDEATION_SERVICE_URL}/debate`` and ``/challenge``
* M9 Scorers         -> ``POST {VALIDATORS_SERVICE_URL}/score-idea``
* M6 Knowledge Base  -> ``POST {KB_SERVICE_URL}/search``
* M11 Verdict Engine -> ``POST {VERDICT_SERVICE_URL}/verdict`` and ``/whatif``
* M12 Critic         -> ``POST {CRITIC_SERVICE_URL}/check``
* M13 AgenticOps     -> ``POST {AGENTOPS_SERVICE_URL}/trace`` (best effort, never blocks a run)
"""

import logging
from dataclasses import asdict, dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.analyst.analyzer import NicheGap, extract_gaps
from services.common.config import Settings, get_settings
from services.common.exceptions import ExternalServiceError
from services.common.llm.client import LLMClient, LLMResponse
from services.common.models import EvidenceChunk
from services.common.schemas.idea_run import TraceRecordSchema
from services.common.schemas.knowledge import EvidenceItemSchema
from services.common.schemas.profile import StudentProfileOut
from services.common.schemas.verdict import (
    DimensionName,
    DimensionScoreSchema,
    VerdictRequest,
    VerdictResponse,
    WhatIfRequest,
    WhatIfResponse,
)
from services.critic.guardrails import ClaimCheckResult, ClaimInput, verify_claims

logger = logging.getLogger(__name__)

if TYPE_CHECKING:  # imported lazily at run time: not every image ships the agent packages
    from services.ideation.debate import DebateSummary
    from services.validators.scorers import ValidationScoringOutput


@dataclass
class KBHit:
    evidence: EvidenceItemSchema
    score: float
    card_name: str
    niche_tags: list[str]
    published_at: date | None = None
    card_summary: str = ""
    card_customer: str = ""
    cached: bool = False  # served from the retrieval cache


def kbhit_to_dict(hit: KBHit) -> dict[str, Any]:
    return {
        "evidence": hit.evidence.model_dump(mode="json"),
        "score": hit.score,
        "card_name": hit.card_name,
        "niche_tags": hit.niche_tags,
        "published_at": hit.published_at.isoformat() if hit.published_at else None,
        "card_summary": hit.card_summary,
        "card_customer": hit.card_customer,
    }


def kbhit_from_dict(data: dict[str, Any]) -> KBHit:
    pub = data.get("published_at")
    return KBHit(
        evidence=EvidenceItemSchema(**data["evidence"]),
        score=float(data.get("score", 0.0)),
        card_name=str(data.get("card_name", "")),
        niche_tags=list(data.get("niche_tags", [])),
        published_at=date.fromisoformat(pub) if isinstance(pub, str) else None,
        card_summary=str(data.get("card_summary", "")),
        card_customer=str(data.get("card_customer", "")),
    )


class ServiceClients:
    def __init__(self, db: Session | None = None, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.http_mode = self.settings.uses_http_services
        self.timeout = self.settings.service_timeout_seconds

    # ---- helpers -------------------------------------------------------------------------
    def _post(
        self, base_url: str, path: str, payload: dict[str, Any], timeout: float | None = None
    ) -> Any:
        url = f"{base_url.rstrip('/')}{path}"
        try:
            with httpx.Client(timeout=timeout or self.timeout) as client:
                resp = client.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise ExternalServiceError(f"{url} unreachable: {exc}") from exc
        if resp.status_code >= 400:
            raise ExternalServiceError(f"{url} returned HTTP {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    def _get(self, base_url: str, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{base_url.rstrip('/')}{path}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(url, params={k: v for k, v in (params or {}).items() if v})
        except httpx.HTTPError as exc:
            raise ExternalServiceError(f"{url} unreachable: {exc}") from exc
        if resp.status_code >= 400:
            raise ExternalServiceError(f"{url} returned HTTP {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    # ---- M9 ------------------------------------------------------------------------------
    def run_scorers(
        self,
        *,
        idea_title: str,
        idea_text: str,
        profile: StudentProfileOut,
        evidence: list[EvidenceItemSchema],
        estimated_hours: float,
        llm: LLMClient,
        extra_features: dict[str, Any] | None = None,
        dimensions: set[DimensionName] | None = None,
    ) -> "ValidationScoringOutput":
        from services.validators.scorers import (
            ScorerCallTelemetry,
            ValidationScoringOutput,
            run_parallel_scorers,
        )

        if not self.http_mode:
            return run_parallel_scorers(
                idea_title=idea_title,
                idea_text=idea_text,
                profile=profile,
                evidence=evidence,
                estimated_hours=estimated_hours,
                llm_client=llm,
                extra_features=extra_features,
                dimensions=dimensions,
            )
        data = self._post(
            self.settings.validators_service_url,
            "/score-idea",
            {
                "idea_title": idea_title,
                "idea_text": idea_text,
                "profile": profile.model_dump(mode="json"),
                "evidence": [e.model_dump(mode="json") for e in evidence],
                "estimated_hours": estimated_hours,
                "extra_features": extra_features,
                "dimensions": sorted(d.value for d in dimensions) if dimensions else None,
            },
            timeout=self.settings.agent_service_timeout_seconds,
        )
        return ValidationScoringOutput(
            scores=[DimensionScoreSchema(**s) for s in data["scores"]],
            telemetry=[ScorerCallTelemetry(**t) for t in data["telemetry"]],
            blocked_injections=int(data["blocked_injections"]),
            flags=dict(data["flags"]),
        )

    # ---- M8 ------------------------------------------------------------------------------
    def run_debate(
        self,
        *,
        profile: StudentProfileOut,
        gaps: list[NicheGap],
        evidence: list[EvidenceItemSchema],
        niche_wish: str | None,
        constraints: str | None,
        max_ideas: int,
        max_rounds: int,
        llm: LLMClient,
    ) -> "DebateSummary":
        from services.ideation.debate import DebateSummary, ProposedIdea, run_ideation_debate

        if not self.http_mode:
            return run_ideation_debate(
                profile=profile,
                gaps=gaps,
                evidence=evidence,
                niche_wish=niche_wish,
                constraints=constraints,
                max_ideas=max_ideas,
                max_rounds=max_rounds,
                llm_client=llm,
            )
        data = self._post(
            self.settings.ideation_service_url,
            "/debate",
            {
                "profile": profile.model_dump(mode="json"),
                "gaps": [asdict(g) for g in gaps],
                "evidence": [e.model_dump(mode="json") for e in evidence],
                "niche_wish": niche_wish,
                "constraints": constraints,
                "max_ideas": max_ideas,
                "max_rounds": max_rounds,
            },
            timeout=self.settings.agent_service_timeout_seconds,
        )
        return DebateSummary(
            **{**data, "survivors": [ProposedIdea(**i) for i in data["survivors"]]}
        )

    def skeptic_challenge(
        self, *, title: str, score_lines: str, evidence_block: str, llm: LLMClient
    ) -> LLMResponse:
        if not self.http_mode:
            from services.ideation.challenge import run_skeptic_challenge

            return run_skeptic_challenge(
                title=title, score_lines=score_lines, evidence_block=evidence_block, llm=llm
            )
        data = self._post(
            self.settings.ideation_service_url,
            "/challenge",
            {"title": title, "score_lines": score_lines, "evidence_block": evidence_block},
            timeout=self.settings.agent_service_timeout_seconds,
        )
        return LLMResponse(**data)

    # ---- M7 ------------------------------------------------------------------------------
    def niche_gaps(self, niche: str | None = None) -> list[NicheGap]:
        if self.http_mode:
            data = self._get(self.settings.analyst_service_url, "/gaps", {"niche": niche})
            return [NicheGap(**g) for g in data]
        if self.db is None:
            raise ExternalServiceError("In-process gap analysis needs a database session")
        return extract_gaps(self.db, niche_name=niche)

    # ---- M6 ------------------------------------------------------------------------------
    def search_kb(self, query: str, *, top_k: int = 8, niche: str | None = None) -> list[KBHit]:
        if self.http_mode:
            data = self._post(
                self.settings.kb_service_url,
                "/search",
                {"query": query[:500], "top_k": top_k, "niche": niche},
            )
            return [
                KBHit(
                    evidence=EvidenceItemSchema(**item["evidence"]),
                    score=float(item.get("score", 0.0)),
                    card_name=str(item.get("card_name", "")),
                    niche_tags=list(item.get("niche_tags", [])),
                    published_at=(
                        date.fromisoformat(item["published_at"])
                        if item.get("published_at")
                        else None
                    ),
                    card_summary=str(item.get("card_summary", "")),
                    card_customer=str(item.get("card_customer", "")),
                    cached=bool(data.get("cache_hit", False)),
                )
                for item in data.get("results", [])
            ]
        if self.db is None:
            raise ExternalServiceError("In-process KB search needs a database session")
        from services.kb.retrieval import cached_search

        found, cache_hit = cached_search(self.db, query=query, top_k=top_k, niche=niche)
        return [
            KBHit(
                evidence=h.evidence,
                score=h.score,
                card_name=h.card_name,
                niche_tags=h.niche_tags,
                published_at=h.published_at,
                card_summary=h.card_summary,
                card_customer=h.card_customer,
                cached=cache_hit,
            )
            for h in found
        ]

    def evidence_hits(self, ids: list[str]) -> list[KBHit]:
        """Load evidence chunks by id (shared Postgres), in the order given; unknown ids skipped."""
        wanted = [i for i in dict.fromkeys(ids) if i and not i.startswith("profile#")]
        if not wanted or self.db is None:
            return []
        from datetime import UTC, datetime

        from sqlalchemy.orm import selectinload

        rows = self.db.scalars(
            select(EvidenceChunk)
            .options(selectinload(EvidenceChunk.card))
            .where(EvidenceChunk.id.in_(wanted))
        ).all()
        by_id = {row.id: row for row in rows if row.card is not None}
        now = datetime.now(UTC)
        return [
            KBHit(
                evidence=EvidenceItemSchema(
                    evidence_id=chunk.id,
                    card_id=chunk.card.id,
                    quote=chunk.text,
                    source=chunk.card.source,
                    url=chunk.card.url,
                    retrieved_at=now,
                ),
                score=0.0,
                card_name=chunk.card.name,
                niche_tags=list(chunk.card.niche_tags or []),
                published_at=chunk.card.published_at,
                card_summary=chunk.card.summary or "",
                card_customer=chunk.card.customer or "",
            )
            for chunk in (by_id[i] for i in wanted if i in by_id)
        ]

    def existing_evidence_ids(self, ids: list[str]) -> set[str]:
        """Which of these evidence ids really exist in the knowledge base (shared Postgres)."""
        wanted = [i for i in ids if i and not i.startswith("profile#")]
        if not wanted or self.db is None:
            return set()
        rows = self.db.scalars(select(EvidenceChunk.id).where(EvidenceChunk.id.in_(wanted)))
        return set(rows.all())

    # ---- M12 -----------------------------------------------------------------------------
    def check_claims(
        self,
        claims: list[ClaimInput],
        *,
        valid_evidence_ids: set[str],
        allow_profile_ids: bool = True,
    ) -> list[ClaimCheckResult]:
        if self.http_mode:
            data = self._post(
                self.settings.critic_service_url,
                "/check",
                {
                    "claims": [{"claim": c.claim, "evidence_ids": c.evidence_ids} for c in claims],
                    "valid_evidence_ids": sorted(valid_evidence_ids),
                    "allow_profile_ids": allow_profile_ids,
                },
            )
            return [ClaimCheckResult(**r) for r in data.get("results", [])]
        return verify_claims(
            claims, valid_evidence_ids=valid_evidence_ids, allow_profile_ids=allow_profile_ids
        )

    # ---- M11 -----------------------------------------------------------------------------
    def compute_verdict(self, req: VerdictRequest) -> VerdictResponse:
        if self.http_mode:
            data = self._post(
                self.settings.verdict_service_url, "/verdict", req.model_dump(mode="json")
            )
            return VerdictResponse(**data)
        from services.verdict.config_loader import load_verdict_config
        from services.verdict.engine import compute_verdict

        cfg = load_verdict_config(
            self.settings.verdict_config_path, overrides=req.config_overrides
        )
        return compute_verdict(req, config=cfg)

    def what_if(
        self,
        req: VerdictRequest,
        *,
        dimension: DimensionName | None = None,
        delta: float | None = None,
    ) -> WhatIfResponse:
        if self.http_mode:
            body = WhatIfRequest(verdict_request=req, dimension=dimension, delta=delta)
            data = self._post(
                self.settings.verdict_service_url, "/whatif", body.model_dump(mode="json")
            )
            return WhatIfResponse(**data)
        from services.verdict.config_loader import load_verdict_config
        from services.verdict.engine import compute_what_if

        cfg = load_verdict_config(
            self.settings.verdict_config_path, overrides=req.config_overrides
        )
        return compute_what_if(req, dimension=dimension, delta=delta, config=cfg)

    # ---- M4 / M5 -------------------------------------------------------------------------
    def scout_transport(self, run_id: str) -> Any:
        """How on-demand scouts reach the internet: always through M5, charged to this run."""
        from services.scouts.connectors import HttpM5Transport, LocalM5Transport

        if self.http_mode:
            return HttpM5Transport(self.settings.tools_service_url, run_id=run_id)
        return LocalM5Transport(run_id=run_id)

    # ---- M13 -----------------------------------------------------------------------------
    def post_trace(self, record: TraceRecordSchema) -> None:
        """Ship a trace record to M13 in http mode. Failures are logged, never raised."""
        if not self.http_mode:
            return
        try:
            self._post(
                self.settings.agentops_service_url, "/trace", record.model_dump(mode="json")
            )
        except Exception as exc:  # tracing must never break a run
            logger.warning("Could not ship trace to M13: %s", exc)
