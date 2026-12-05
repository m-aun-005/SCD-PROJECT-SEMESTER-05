"""M3 Orchestrator: the Discover and Validate workflows as explicit, testable state machines.

Validate (Project.pdf §3.2):
  1 intake (input rail, clarify) -> 2 evidence (M6; scout on demand via M4 + M5 when the KB has
  too few matching cards, after the student approves) -> 3 scorers (M9 + M10, parallel)
  -> 4 features (M6/M7) -> 5 verdict (M11) -> 6 challenge (Skeptic M8 + Critic M12)
  -> 7 stability / what-would-make-GO (M11) -> 8 card (trace + cost to M13)

Discover (Project.pdf §3.1):
  niches + gaps (M7) -> debate (M8, <= 3 rounds, Critic M12) -> survivors through Validate.

Every step writes a trace record and (optionally) a live event; every LLM step is checked
against the run budget (cost, tokens, steps, pages) and pauses for approval when it would go over.
The language model never decides the verdict: only M11 does.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.common.clients import KBHit, ServiceClients
from services.common.config import get_settings
from services.common.exceptions import AppError
from services.common.llm.client import LLMClient, prompt_bundle_label
from services.common.models import Niche
from services.common.schemas.idea_run import ACTION_SCOUT_ON_DEMAND, TraceRecordSchema
from services.common.schemas.knowledge import EvidenceItemSchema
from services.common.schemas.profile import StudentProfileOut
from services.common.schemas.verdict import (
    ChallengeObjection,
    DimensionName,
    DimensionScoreSchema,
    GateInputs,
    VerdictRequest,
    VerdictResponse,
)
from services.critic.guardrails import ClaimInput, sanitize_evidence_for_prompt, validate_user_input
from services.ideation.debate import ProposedIdea
from services.orchestrator.budget import RunBudget
from services.orchestrator.gates import DuplicateCheck, detect_duplicate, detect_risk_blocker
from services.orchestrator.scouting import idea_terms, relevant_card_count, scout_on_demand

# Live progress sink: (agent, step, message, cost_delta_usd)
EventSink = Callable[[str, str, str, float], None]

ACTION_SCORERS = "parallel_validation_scorers"
ACTION_CHALLENGE = "skeptic_challenge"
ACTION_DISCOVER = "ideation_and_validation"
ACTION_EVIDENCE = "deep_search"
ACTION_SCOUT = ACTION_SCOUT_ON_DEMAND

# Rough per-step estimates used for budget pre-checks (real spend is charged afterwards)
_EST_SCORER_TOKENS = 4 * 2500
_EST_CHALLENGE_TOKENS = 2500
_EST_DISCOVER_TOKENS = 6000
_EVIDENCE_TOP_K = 8
_MAX_SEED_EVIDENCE = 6  # gap evidence a Discover idea brings into its validation


@dataclass
class OrchestratorResult:
    status: str  # completed | awaiting_approval | awaiting_answer | failed
    verdict: VerdictResponse | None = None
    discovered_ideas: list[tuple[ProposedIdea, VerdictResponse]] = field(default_factory=list)
    # Gate inputs per discovered idea, keyed by the verdict's temporary idea_id
    discovered_gate_inputs: dict[str, GateInputs] = field(default_factory=dict)
    traces: list[TraceRecordSchema] = field(default_factory=list)
    total_cost_usd: float = 0.0
    pending_approval_action: str | None = None
    pending_approval_cost_usd: float | None = None
    pending_question: str | None = None
    pending_question_key: str | None = None
    # Checkpoint so a resumed run re-runs only what changed (evidence is reused)
    evidence_hits: list[KBHit] = field(default_factory=list)
    gate_inputs: GateInputs | None = None
    budget: dict[str, float | int] = field(default_factory=dict)
    error: str | None = None


class _Tracer:
    """Collects trace records for one run, charges the budget and streams live events."""

    def __init__(
        self,
        *,
        run_id: str,
        budget: RunBudget,
        clients: ServiceClients,
        traces_dir: str,
        on_event: EventSink | None,
    ) -> None:
        self.run_id = run_id
        self.budget = budget
        self.clients = clients
        self.traces_dir = traces_dir
        self.on_event = on_event
        self.records: list[TraceRecordSchema] = []
        self._flushed = 0
        self._last_step_id: int | None = None

    def record(
        self,
        agent: str,
        kind: str,
        tool: str | None,
        inp: str,
        out: str,
        *,
        tokens_in: int = 0,
        tokens_out: int = 0,
        cost_usd: float = 0.0,
        latency_ms: int = 1,
        retries: int = 0,
        model: str | None = None,
        error: str | None = None,
        cache_hit: bool = False,
        pages: int = 0,
        event_step: str | None = None,
        event_message: str | None = None,
    ) -> None:
        self.budget.charge(
            cost_usd=cost_usd, tokens=tokens_in + tokens_out, steps=1, pages=pages
        )
        rec = TraceRecordSchema(
            run_id=self.run_id,
            step_id=len(self.records) + 1,
            parent_step=self._last_step_id,
            agent=agent,
            kind=kind,
            tool=tool,
            input=inp[:400],
            output=out[:400],
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=max(1, latency_ms),
            retries=retries,
            model=model,
            cache_hit=cache_hit,
            error=error,
            ts=datetime.now(UTC),
        )
        self.records.append(rec)
        self._last_step_id = rec.step_id
        self.clients.post_trace(rec)
        if self.on_event is not None and event_step is not None:
            self.on_event(agent, event_step, event_message or out, cost_usd)

    def emit(self, agent: str, step: str, message: str) -> None:
        if self.on_event is not None:
            self.on_event(agent, step, message, 0.0)

    def flush(self) -> None:
        new = self.records[self._flushed :]
        if not new:
            return
        _write_trace_jsonl(self.run_id, new, traces_dir=self.traces_dir)
        self._flushed = len(self.records)


def _write_trace_jsonl(
    run_id: str, traces: list[TraceRecordSchema], traces_dir: str = "traces"
) -> None:
    out_dir = Path(traces_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{run_id}.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        for t in traces:
            fh.write(json.dumps(t.model_dump(mode="json"), default=str) + "\n")


def record_cache_hit(
    *, run_id: str, clients: ServiceClients, on_event: EventSink | None, message: str
) -> None:
    """Make a verdict served from the cache visible in the trace, dashboard and live activity."""
    tracer = _Tracer(
        run_id=run_id,
        budget=RunBudget.from_settings(0.0),
        clients=clients,
        traces_dir=get_settings().traces_dir,
        on_event=on_event,
    )
    tracer.record(
        "orchestrator", "decision", "verdict_cache", run_id, "cache hit", cache_hit=True,
        event_step="verdict", event_message=message,
    )
    tracer.flush()


def _niche_trend_features(db: Session | None, hits: list[KBHit]) -> dict[str, Any]:
    """M7 computed features: trend of the niche the evidence falls into."""
    if db is None or not hits:
        return {}
    tags = [t.lower() for h in hits for t in h.niche_tags[:1]]
    if not tags:
        return {}
    top_tag = max(set(tags), key=tags.count)
    niche = db.scalar(select(Niche).where(Niche.name == top_tag))
    if niche is None:
        return {"niche": top_tag}
    return {
        "niche": niche.name,
        "niche_size": niche.size,
        "trend_growth": niche.trend_slope,
        "niche_status": niche.status,
    }


def _run_challenge(
    *,
    tracer: _Tracer,
    llm: LLMClient,
    clients: ServiceClients,
    title: str,
    scores: list[DimensionScoreSchema],
    evidence: list[EvidenceItemSchema],
) -> list[ChallengeObjection]:
    """Step 6: the Skeptic argues against the scores, the Critic keeps evidence-backed ones."""
    sanitized_ev, _, valid_ids = sanitize_evidence_for_prompt(evidence)
    score_lines = "\n".join(
        f"- {s.dimension.value}: {s.score} (conf {s.confidence}) cites {s.evidence_ids}: {s.reason}"
        for s in scores
    )
    t0 = time.perf_counter()
    try:
        resp = clients.skeptic_challenge(
            title=title, score_lines=score_lines, evidence_block=sanitized_ev, llm=llm
        )
    except Exception as exc:
        tracer.record(
            "skeptic",
            "llm_call",
            "challenge",
            title,
            "skeptic unavailable; no objections applied",
            error=str(exc)[:200],
            latency_ms=int((time.perf_counter() - t0) * 1000),
            event_step="challenge",
            event_message="Skeptic unavailable; verdict computed without challenge.",
        )
        return []

    raw = (resp.parsed_json or {}).get("objections", [])
    proposals: list[tuple[DimensionName, str, list[str]]] = []
    if isinstance(raw, list):
        for obj in raw:
            if not isinstance(obj, dict):
                continue
            try:
                dim = DimensionName(str(obj.get("dimension", "")))
            except ValueError:
                continue
            cited = [str(x) for x in obj.get("evidence_ids", [])]
            proposals.append((dim, str(obj.get("claim", ""))[:500], cited))
    tracer.record(
        "skeptic",
        "llm_call",
        "challenge",
        title,
        f"objections={len(proposals)}",
        tokens_in=resp.tokens_in,
        tokens_out=resp.tokens_out,
        cost_usd=resp.cost_usd,
        latency_ms=resp.latency_ms,
        retries=resp.retries,
        model=resp.model,
        event_step="challenge",
        event_message=f"Skeptic raised {len(proposals)} objection(s).",
    )
    if not proposals:
        return []

    checks = clients.check_claims(
        [ClaimInput(claim=c, evidence_ids=ev) for _, c, ev in proposals],
        valid_evidence_ids=valid_ids,
        allow_profile_ids=True,
    )
    accepted: list[ChallengeObjection] = []
    for (dim, claim, _), chk in zip(proposals, checks, strict=True):
        if chk.supported:
            accepted.append(
                ChallengeObjection(
                    dimension=dim,
                    claim=claim,
                    evidence_ids=chk.valid_evidence_ids,
                    critic_accepted=True,
                )
            )
    tracer.record(
        "critic",
        "decision",
        "check_claims",
        f"objections={len(proposals)}",
        f"accepted={len(accepted)} discarded={len(proposals) - len(accepted)}",
        event_step="challenge",
        event_message=(
            f"Critic accepted {len(accepted)} evidence-backed objection(s), "
            f"discarded {len(proposals) - len(accepted)}."
        ),
    )
    return accepted


def _validate(
    *,
    db: Session | None,
    tracer: _Tracer,
    clients: ServiceClients,
    llm: LLMClient,
    idea_id: str,
    version: int,
    title: str,
    description: str,
    target_user: str,
    profile: StudentProfileOut,
    estimated_hours: float | None,
    estimated_llm_step_cost: float,
    cached_hits: list[KBHit] | None,
    allow_clarify: bool,
    run_challenge: bool,
    seed_hits: list[KBHit] | None = None,
    allow_scout: bool = False,
    declined_actions: set[str] | None = None,
    previous_scores: list[DimensionScoreSchema] | None = None,
    rerun_dimensions: set[DimensionName] | None = None,
    previous_gate_inputs: dict[str, Any] | None = None,
) -> OrchestratorResult:
    budget = tracer.budget

    # 1. Intake: input rail (M12)
    try:
        clean_title = validate_user_input(title, field_name="title")
        clean_desc = validate_user_input(description, field_name="description")
        clean_user = (
            validate_user_input(target_user, field_name="target_user")
            if target_user.strip()
            else ""
        )
    except AppError as exc:
        tracer.record(
            "critic", "decision", "input_rail", title, "blocked", error=exc.message,
            event_step="intake", event_message=f"Input rejected: {exc.message}",
        )
        return OrchestratorResult(status="failed", error=exc.message)
    tracer.record(
        "critic", "decision", "input_rail", clean_title, "passed",
        event_step="intake", event_message=f"Intake: '{clean_title}' passed the input rail.",
    )

    # 2. Evidence (M6), reused from the checkpoint when the run is resumed
    if cached_hits is not None:
        hits = cached_hits
        tracer.record(
            "kb_retriever", "tool_call", "search_kb", clean_title,
            f"reused={len(hits)}", cache_hit=True,
            event_step="evidence", event_message=f"Reused {len(hits)} evidence items.",
        )
    else:
        reason = budget.check(action=ACTION_EVIDENCE, est_pages=_EVIDENCE_TOP_K, est_steps=1)
        if reason:
            return _pause_for_approval(tracer, ACTION_EVIDENCE, 0.0, reason)
        t0 = time.perf_counter()
        hits = _search_evidence(clients, f"{clean_title} {clean_desc}", seed_hits)
        if allow_scout and db is not None:
            scouted = _scout_if_thin(
                db=db, tracer=tracer, clients=clients, title=clean_title, hits=hits,
                declined=declined_actions or set(),
            )
            if isinstance(scouted, OrchestratorResult):
                return scouted
            if scouted:
                hits = _search_evidence(clients, f"{clean_title} {clean_desc}", seed_hits)
        n_cards = len({h.evidence.card_id for h in hits})
        n_platforms = len({h.evidence.source for h in hits})
        cache_hit = bool(hits) and all(h.cached for h in hits if h.evidence.evidence_id)
        tracer.record(
            "kb_retriever", "tool_call", "search_kb", clean_title, f"retrieved={len(hits)}",
            latency_ms=int((time.perf_counter() - t0) * 1000), pages=len(hits),
            cache_hit=cache_hit,
            event_step="evidence",
            event_message=(
                f"Retrieved {len(hits)} evidence items from {n_cards} cards on "
                f"{n_platforms} platform(s){' (cache hit)' if cache_hit else ''}."
            ),
        )
    evidence = [h.evidence for h in hits]

    # Gate facts found in code: risk rail + duplicate check (M11 still decides)
    risk_blocker = detect_risk_blocker(clean_title, clean_desc)
    dup: DuplicateCheck = detect_duplicate(
        title=clean_title, description=clean_desc, target_user=clean_user, hits=hits
    )
    tracer.record(
        "gate_checker", "decision", "risk_and_duplicate", clean_title,
        f"risk_blocker={risk_blocker} duplicate={dup.product} candidate={dup.candidate}",
    )

    # Clarify: ask only questions whose answer can change the verdict
    if allow_clarify:
        if estimated_hours is None:
            return _ask(
                tracer, hits, "estimated_hours",
                "Approximately how many hours will the MVP take to build? "
                f"(Your profile has {profile.total_available_hours:.0f} hours available; "
                "this decides the Feasibility gate.)",
            )
        if dup.needs_target_user:
            return _ask(
                tracer, hits, "target_user",
                f"'{dup.candidate}' already looks like this product"
                + (f" for {dup.candidate_customer}" if dup.candidate_customer else "")
                + ". Who exactly is your target user? (Decides the Duplicate gate.)",
            )
    hours = float(estimated_hours or 0.0)

    # Re-score: keep every score whose dimension did not change
    partial = previous_scores is not None and rerun_dimensions is not None
    before = previous_gate_inputs or {}

    # 3. Scorers (M9 + M10), budget-checked
    reason = budget.check(
        action=ACTION_SCORERS,
        est_cost_usd=estimated_llm_step_cost,
        est_tokens=_EST_SCORER_TOKENS,
        est_steps=4,
    )
    if reason:
        result = _pause_for_approval(tracer, ACTION_SCORERS, estimated_llm_step_cost, reason)
        result.evidence_hits = hits
        return result

    # 4. Features (M6/M7) are computed in code and passed to the scorers
    extra = _niche_trend_features(db, hits)
    tracer.emit(
        "orchestrator",
        "scorers",
        "Re-running only the scorer for the changed dimension."
        if partial
        else "Running 4 scorers in parallel.",
    )
    scoring = clients.run_scorers(
        idea_title=clean_title,
        idea_text=clean_desc,
        profile=profile,
        evidence=evidence,
        estimated_hours=hours,
        llm=llm,
        extra_features=extra,
        dimensions=rerun_dimensions if partial else None,
    )
    for tel in scoring.telemetry:
        tracer.record(
            tel.agent, "llm_call", "score_rubric", clean_title,
            f"abstained={tel.abstained}" + (" fallback_used=True" if tel.fallback_used else ""),
            tokens_in=tel.tokens_in, tokens_out=tel.tokens_out, cost_usd=tel.cost_usd,
            latency_ms=tel.latency_ms, retries=tel.retries, model=tel.model, error=tel.error,
            event_step="scorers",
            event_message=(
                f"{tel.agent} {'abstained' if tel.abstained else 'scored'}"
                f" (${tel.cost_usd:.4f})."
            ),
        )
    if scoring.blocked_injections:
        tracer.record(
            "critic", "decision", "sanitizer", clean_title,
            f"blocked_injections={scoring.blocked_injections}",
            event_step="evidence",
            event_message=f"Blocked {scoring.blocked_injections} injection attempt(s) in evidence.",
        )

    fresh = {s.dimension for s in scoring.scores}
    if previous_scores is not None and rerun_dimensions is not None:
        new = {s.dimension: s for s in scoring.scores if s.dimension in rerun_dimensions}
        scoring.scores = [new.get(s.dimension, s) for s in previous_scores]
        fresh = set(new)
        tracer.record(
            "orchestrator", "decision", "reuse_scores",
            ",".join(sorted(d.value for d in fresh)),
            f"reused={len(scoring.scores) - len(fresh)}", cache_hit=True,
            event_step="scorers",
            event_message=f"Reused {len(scoring.scores) - len(fresh)} unchanged score(s).",
        )

    hit_names = {h.card_name.strip().lower(): h.card_name for h in hits if h.card_name.strip()}
    risk_score = next(s for s in scoring.scores if s.dimension == DimensionName.RISK)
    if (
        not risk_blocker
        and scoring.flags.get("blocker")
        and risk_score.model != "abstained"
        and risk_score.score <= 1.0
    ):
        risk_blocker = scoring.flags["blocker"]
    duplicate_product = dup.product
    scorer_dup = scoring.flags.get("duplicate_product", "")
    if not duplicate_product and scorer_dup.strip().lower() in hit_names and clean_user:
        # Only a competitor that exists in the knowledge base can trigger the gate
        duplicate_product = hit_names[scorer_dup.strip().lower()]

    # Gate facts from a dimension that was not re-scored stay as they were
    if partial and DimensionName.RISK not in fresh:
        risk_blocker = before.get("risk_blocker") or risk_blocker
    if partial and DimensionName.COMPETITION not in fresh:
        duplicate_product = before.get("duplicate_product") or duplicate_product

    # 6. Challenge: Skeptic (M8) + Critic (M12)
    objections: list[ChallengeObjection] = []
    if run_challenge and evidence:
        reason = budget.check(
            action=ACTION_CHALLENGE,
            est_cost_usd=estimated_llm_step_cost / 4,
            est_tokens=_EST_CHALLENGE_TOKENS,
            est_steps=2,
        )
        if reason:
            tracer.record(
                "orchestrator", "decision", "budget_gate", ACTION_CHALLENGE, reason,
                event_step="challenge", event_message="Challenge skipped: run budget reached.",
            )
        else:
            objections = _run_challenge(
                tracer=tracer, llm=llm, clients=clients, title=clean_title,
                scores=[s for s in scoring.scores if s.dimension in fresh], evidence=evidence,
            )
            # Reused scores already carry their earlier penalties: never apply them twice
            objections = [o for o in objections if o.dimension in fresh]

    # 5 + 7. Verdict, stability and what-would-make-GO (M11, deterministic)
    gate_inputs = GateInputs(
        n_sources=len({e.card_id for e in evidence}),
        n_platforms=len({e.source for e in evidence}),
        estimated_hours=hours,
        available_hours=profile.total_available_hours,
        risk_blocker=risk_blocker,
        duplicate_product=duplicate_product,
    )
    verdict_req = VerdictRequest(
        idea_id=idea_id,
        version=version,
        run_id=tracer.run_id,
        goal=profile.goal,
        scores=scoring.scores,
        gate_inputs=gate_inputs,
        challenge_objections=objections,
    )
    verdict = clients.compute_verdict(verdict_req)
    verdict.versions.prompts = prompt_bundle_label()
    verdict.versions.model = ",".join(
        sorted({s.model for s in verdict.scores if s.model and s.model != "abstained"})
    )
    tracer.record(
        "verdict_engine", "decision", "compute_verdict",
        f"score={verdict.score}", f"verdict={verdict.verdict.value}",
        event_step="verdict",
        event_message=(
            f"Verdict {verdict.verdict.value} ({verdict.stability.value}), "
            f"score {verdict.score:.1f}, confidence {verdict.confidence:.2f}."
        ),
    )
    return OrchestratorResult(
        status="completed",
        verdict=verdict,
        evidence_hits=hits,
        gate_inputs=gate_inputs,
    )


def _search_evidence(
    clients: ServiceClients, query: str, seed_hits: list[KBHit] | None
) -> list[KBHit]:
    hits = clients.search_kb(query, top_k=_EVIDENCE_TOP_K)
    if seed_hits:
        # Discover: the cards the idea was built from come first, then the fresh search
        seen = {h.evidence.evidence_id for h in seed_hits}
        hits = list(seed_hits) + [h for h in hits if h.evidence.evidence_id not in seen]
        hits = hits[: _EVIDENCE_TOP_K + len(seed_hits)]
    return hits


def _scout_if_thin(
    *,
    db: Session,
    tracer: _Tracer,
    clients: ServiceClients,
    title: str,
    hits: list[KBHit],
    declined: set[str],
) -> OrchestratorResult | bool:
    """Validate step 2, "scout on demand" (M4 via M5, then M6i).

    Returns a pause for approval, True when new cards were added (search again), else False.
    """
    settings = get_settings()
    terms = idea_terms(title)
    matching = relevant_card_count(hits, terms)
    if (
        not settings.scout_on_demand_enabled
        or not terms
        or matching >= settings.scout_on_demand_min_cards
    ):
        return False
    query = " ".join(terms[:3])
    if ACTION_SCOUT in declined:
        tracer.record(
            "scout", "decision", "scout_on_demand", query, "declined",
            event_step="evidence",
            event_message="Live scouting declined: continuing with the knowledge base only.",
        )
        return False
    if ACTION_SCOUT not in tracer.budget.approved_actions:
        return _pause_for_approval(
            tracer, ACTION_SCOUT, 0.0,
            f"Only {matching} card(s) in the knowledge base match '{title}'. Search Hacker News "
            f"and GitHub live for '{query}'? Up to 4 pages through M5, no model cost; new cards "
            "are added to the knowledge base. Declining continues with the current evidence.",
        )
    t0 = time.perf_counter()
    report = scout_on_demand(
        db, terms=terms, transport=clients.scout_transport(tracer.run_id),
        limit=settings.scout_on_demand_limit,
    )
    tracer.record(
        "scout", "tool_call", "scout_on_demand", query, report.summary(),
        latency_ms=int((time.perf_counter() - t0) * 1000), pages=report.pages,
        error="; ".join(f"{s}: {e}" for s, e in report.errors.items()) or None,
        event_step="evidence",
        event_message=f"Live scouting for '{query}': {report.summary()}.",
    )
    return report.added > 0


def _ask(tracer: _Tracer, hits: list[KBHit], key: str, question: str) -> OrchestratorResult:
    tracer.record(
        "intake", "decision", "clarify", key, question,
        event_step="clarify", event_message=question,
    )
    return OrchestratorResult(
        status="awaiting_answer",
        pending_question=question,
        pending_question_key=key,
        evidence_hits=hits,
    )


def _pause_for_approval(
    tracer: _Tracer, action: str, est_cost: float, reason: str
) -> OrchestratorResult:
    tracer.record(
        "orchestrator", "decision", "budget_gate", action, reason,
        event_step="approval", event_message=f"Paused for approval: {reason}",
    )
    return OrchestratorResult(
        status="awaiting_approval",
        pending_approval_action=action,
        pending_approval_cost_usd=round(max(est_cost, 0.0), 6),
    )


def _finish(tracer: _Tracer, result: OrchestratorResult) -> OrchestratorResult:
    tracer.flush()
    result.traces = list(tracer.records)
    result.total_cost_usd = tracer.budget.cost_usd
    result.budget = tracer.budget.snapshot()
    return result


def run_validate_workflow(
    db: Session | None,
    *,
    run_id: str,
    idea_id: str,
    version: int,
    title: str,
    description: str,
    profile: StudentProfileOut,
    estimated_hours: float | None,
    budget_usd: float,
    target_user: str = "",
    llm_client: LLMClient | None = None,
    traces_dir: str | None = None,
    estimated_llm_step_cost: float = 0.01,
    on_event: EventSink | None = None,
    approved_actions: set[str] | None = None,
    cached_hits: list[KBHit] | None = None,
    allow_clarify: bool = True,
    run_challenge: bool = True,
    clients: ServiceClients | None = None,
    spent_usd: float = 0.0,
    declined_actions: set[str] | None = None,
    allow_scout: bool | None = None,
    previous_scores: list[DimensionScoreSchema] | None = None,
    rerun_dimensions: set[DimensionName] | None = None,
    previous_gate_inputs: dict[str, Any] | None = None,
) -> OrchestratorResult:
    """Execute the Validate workflow for one idea (see module docstring).

    ``allow_scout`` defaults to ``allow_clarify``: re-score runs keep the evidence they had.
    """
    svc = clients or ServiceClients(db)
    budget = RunBudget.from_settings(budget_usd, approved_actions)
    budget.charge(cost_usd=spent_usd)
    tracer = _Tracer(
        run_id=run_id,
        budget=budget,
        clients=svc,
        traces_dir=traces_dir or get_settings().traces_dir,
        on_event=on_event,
    )
    result = _validate(
        db=db,
        tracer=tracer,
        clients=svc,
        llm=llm_client or LLMClient(),
        idea_id=idea_id,
        version=version,
        title=title,
        description=description,
        target_user=target_user,
        profile=profile,
        estimated_hours=estimated_hours,
        estimated_llm_step_cost=estimated_llm_step_cost,
        cached_hits=cached_hits,
        allow_clarify=allow_clarify,
        run_challenge=run_challenge,
        allow_scout=allow_clarify if allow_scout is None else allow_scout,
        declined_actions=declined_actions,
        previous_scores=previous_scores,
        rerun_dimensions=rerun_dimensions,
        previous_gate_inputs=previous_gate_inputs,
    )
    return _finish(tracer, result)


def run_discover_workflow(
    db: Session | None,
    *,
    run_id: str,
    profile: StudentProfileOut,
    niche_wish: str | None,
    max_ideas: int,
    budget_usd: float,
    llm_client: LLMClient | None = None,
    traces_dir: str | None = None,
    on_event: EventSink | None = None,
    approved_actions: set[str] | None = None,
    clients: ServiceClients | None = None,
    spent_usd: float = 0.0,
    estimated_llm_step_cost: float = 0.02,
    run_challenge: bool = True,
    constraints: str | None = None,
) -> OrchestratorResult:
    """Execute the Discover workflow: gaps -> debate -> validate every survivor -> rank."""
    svc = clients or ServiceClients(db)
    llm = llm_client or LLMClient()
    budget = RunBudget.from_settings(budget_usd, approved_actions)
    budget.charge(cost_usd=spent_usd)
    tracer = _Tracer(
        run_id=run_id,
        budget=budget,
        clients=svc,
        traces_dir=traces_dir or get_settings().traces_dir,
        on_event=on_event,
    )

    # Input rail (M12): constraints are the student's own text and go into prompts
    try:
        clean_constraints = (
            validate_user_input(constraints, field_name="constraints")
            if constraints and constraints.strip()
            else None
        )
    except AppError as exc:
        tracer.record(
            "critic", "decision", "input_rail", "constraints", "blocked", error=exc.message,
            event_step="intake", event_message=f"Input rejected: {exc.message}",
        )
        return _finish(tracer, OrchestratorResult(status="failed", error=exc.message))

    # Niches and gaps (M7) + evidence (M6)
    gaps = svc.niche_gaps(niche_wish)
    query = niche_wish or " ".join(profile.interests) or "developer tools"
    t0 = time.perf_counter()
    hits = svc.search_kb(query, top_k=10, niche=None)
    tracer.record(
        "analyst", "tool_call", "extract_gaps", niche_wish or "general",
        f"gaps={len(gaps)} evidence={len(hits)}",
        latency_ms=int((time.perf_counter() - t0) * 1000), pages=len(hits),
        event_step="niches",
        event_message=(
            f"Found {len(gaps)} niche gap(s) and {len(hits)} evidence items for "
            f"'{niche_wish or 'general'}'."
        ),
    )

    reason = budget.check(
        action=ACTION_DISCOVER,
        est_cost_usd=estimated_llm_step_cost,
        est_tokens=_EST_DISCOVER_TOKENS,
        est_steps=4,
    )
    if reason:
        return _finish(
            tracer, _pause_for_approval(tracer, ACTION_DISCOVER, estimated_llm_step_cost, reason)
        )

    tracer.emit("ideator", "ideation", "Ideator, Gap Analyst and Skeptic are debating.")
    try:
        debate = svc.run_debate(
            constraints=clean_constraints,
            profile=profile,
            gaps=gaps,
            evidence=[h.evidence for h in hits],
            niche_wish=niche_wish,
            max_ideas=max_ideas,
            max_rounds=3,
            llm=llm,
        )
    except Exception as exc:
        tracer.record(
            "ideation_debate", "llm_call", "debate_loop", query, "failed", error=str(exc)[:200],
            event_step="ideation", event_message=f"Ideation failed: {exc}",
        )
        return _finish(tracer, OrchestratorResult(status="failed", error=f"Ideation failed: {exc}"))
    tracer.record(
        "ideation_debate", "llm_call", "debate_loop",
        f"rounds={debate.rounds_run}",
        f"survivors={len(debate.survivors)} dropped={len(debate.dropped_titles)}",
        tokens_in=debate.tokens_in, tokens_out=debate.tokens_out,
        cost_usd=debate.total_cost_usd,
        event_step="ideation",
        event_message=(
            f"Debate ran {debate.rounds_run} round(s): {len(debate.survivors)} survivor(s), "
            f"dropped {debate.dropped_titles or 'none'}."
        ),
    )

    validated: list[tuple[ProposedIdea, VerdictResponse]] = []
    gate_inputs_by_id: dict[str, GateInputs] = {}
    for idx, idea in enumerate(debate.survivors):
        # Validate each idea on the gap evidence it was built from, not only a title search
        idea_seed = svc.evidence_hits(idea.gap_evidence_ids[:_MAX_SEED_EVIDENCE])
        tracer.emit("orchestrator", "validate", f"Validating survivor {idx + 1}: {idea.title}")
        sub = _validate(
            db=db,
            tracer=tracer,
            clients=svc,
            llm=llm,
            idea_id=f"disc_{run_id}_{idx}",
            version=1,
            title=idea.title,
            description=idea.description,
            target_user=idea.target_user,
            profile=profile,
            estimated_hours=idea.estimated_hours,
            # Discover already paid for the debate; survivors share the remaining budget
            estimated_llm_step_cost=0.0,
            cached_hits=None,
            allow_clarify=False,
            run_challenge=run_challenge,
            seed_hits=idea_seed,
        )
        if sub.verdict is not None:
            validated.append((idea, sub.verdict))
            if sub.gate_inputs is not None:
                gate_inputs_by_id[sub.verdict.idea_id] = sub.gate_inputs
        elif sub.status == "awaiting_approval":
            tracer.emit("orchestrator", "validate", "Budget reached; remaining ideas skipped.")
            break

    validated.sort(key=lambda pair: pair[1].score, reverse=True)
    tracer.emit("orchestrator", "result", f"Ranked {len(validated)} idea(s).")
    return _finish(
        tracer,
        OrchestratorResult(
            status="completed",
            discovered_ideas=validated,
            discovered_gate_inputs=gate_inputs_by_id,
        ),
    )
