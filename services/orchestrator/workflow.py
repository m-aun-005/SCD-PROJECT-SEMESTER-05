import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from services.analyst.analyzer import extract_gaps
from services.common.config import get_settings
from services.common.llm.client import LLMClient
from services.common.schemas.idea_run import TraceRecordSchema
from services.common.schemas.knowledge import EvidenceItemSchema
from services.common.schemas.profile import StudentProfileOut
from services.common.schemas.verdict import (
    DimensionName,
    DimensionScoreSchema,
    GateInputs,
    VerdictRequest,
    VerdictResponse,
)
from services.critic.guardrails import check_budget_approval, validate_user_input
from services.ideation.debate import ProposedIdea, run_ideation_debate
from services.kb.search import hybrid_search
from services.validators.scorers import run_parallel_scorers
from services.verdict.config_loader import load_verdict_config
from services.verdict.engine import compute_verdict


@dataclass
class OrchestratorResult:
    status: str  # completed | awaiting_approval | awaiting_answer | failed
    verdict: VerdictResponse | None = None
    discovered_ideas: list[tuple[ProposedIdea, VerdictResponse]] = field(default_factory=list)
    traces: list[TraceRecordSchema] = field(default_factory=list)
    total_cost_usd: float = 0.0
    pending_approval_action: str | None = None
    pending_approval_cost_usd: float | None = None
    error: str | None = None


def _write_trace_jsonl(
    run_id: str, traces: list[TraceRecordSchema], traces_dir: str = "traces"
) -> None:
    out_dir = Path(traces_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{run_id}.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        for t in traces:
            fh.write(json.dumps(t.model_dump(mode="json"), default=str) + "\n")


def run_validate_workflow(
    db: Session,
    *,
    run_id: str,
    idea_id: str,
    version: int,
    title: str,
    description: str,
    profile: StudentProfileOut,
    estimated_hours: float,
    budget_usd: float,
    llm_client: LLMClient | None = None,
    traces_dir: str = "traces",
    estimated_llm_step_cost: float = 0.01,
) -> OrchestratorResult:
    """Execute Validate workflow: Intake -> Evidence (M6) -> 4 Scorers (M9) -> Verdict (M11)."""
    traces: list[TraceRecordSchema] = []
    step_counter = 0
    total_cost = 0.0

    def add_trace(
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
    ) -> None:
        nonlocal step_counter, total_cost
        step_counter += 1
        total_cost = round(total_cost + cost_usd, 6)
        traces.append(
            TraceRecordSchema(
                run_id=run_id,
                step_id=step_counter,
                parent_step=None,
                agent=agent,
                kind=kind,
                tool=tool,
                input=inp[:400],
                output=out[:400],
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
                retries=retries,
                model=model,
                cache_hit=False,
                error=error,
                ts=datetime.now(UTC),
            )
        )

    # 1. Input Rail (M12)
    clean_title = validate_user_input(title, field_name="title")
    clean_desc = validate_user_input(description, field_name="description")
    add_trace("critic", "decision", "input_rail", title, "passed")

    # 2. Evidence retrieval (M6)
    t0 = time.perf_counter()
    hits = hybrid_search(db, query=f"{clean_title} {clean_desc}", top_k=8)
    evidence: list[EvidenceItemSchema] = [h.evidence for h in hits]
    add_trace(
        "kb_retriever",
        "tool_call",
        "search_kb",
        clean_title,
        f"retrieved={len(evidence)}",
        latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
    )

    # 3. Budget gate (M12)
    over_budget, budget_reason = check_budget_approval(
        current_cost_usd=total_cost,
        estimated_next_cost_usd=estimated_llm_step_cost,
        budget_usd=budget_usd,
    )
    if over_budget:
        add_trace("orchestrator", "decision", "budget_gate", str(budget_usd), budget_reason)
        _write_trace_jsonl(run_id, traces, traces_dir=traces_dir)
        return OrchestratorResult(
            status="awaiting_approval",
            traces=traces,
            total_cost_usd=total_cost,
            pending_approval_action="parallel_validation_scorers",
            pending_approval_cost_usd=estimated_llm_step_cost,
        )

    # 4. Four Parallel Scorers (M9)
    scoring_out = run_parallel_scorers(
        idea_title=clean_title,
        idea_text=clean_desc,
        profile=profile,
        evidence=evidence,
        estimated_hours=estimated_hours,
        llm_client=llm_client,
    )
    for tel in scoring_out.telemetry:
        add_trace(
            tel.agent,
            "llm_call",
            "score_rubric",
            clean_title,
            f"abstained={tel.abstained}",
            tokens_in=tel.tokens_in,
            tokens_out=tel.tokens_out,
            cost_usd=tel.cost_usd,
            latency_ms=tel.latency_ms,
            retries=tel.retries,
            model=tel.model,
            error=tel.error,
        )

    # 5. Deterministic Verdict Engine (M11)
    sources = {e.card_id for e in evidence}
    platforms = {e.source for e in evidence}
    cfg = load_verdict_config(get_settings().verdict_config_path)
    verdict_req = VerdictRequest(
        idea_id=idea_id,
        version=version,
        run_id=run_id,
        goal=profile.goal,
        scores=scoring_out.scores,
        gate_inputs=GateInputs(
            n_sources=len(sources),
            n_platforms=len(platforms),
            estimated_hours=estimated_hours,
            available_hours=profile.total_available_hours,
        ),
    )
    verdict_resp = compute_verdict(verdict_req, config=cfg)
    add_trace(
        "verdict_engine",
        "decision",
        "compute_verdict",
        f"score={verdict_resp.score}",
        f"verdict={verdict_resp.verdict.value}",
    )

    _write_trace_jsonl(run_id, traces, traces_dir=traces_dir)
    return OrchestratorResult(
        status="completed",
        verdict=verdict_resp,
        traces=traces,
        total_cost_usd=total_cost,
    )


def run_discover_workflow(
    db: Session,
    *,
    run_id: str,
    profile: StudentProfileOut,
    niche_wish: str | None,
    max_ideas: int,
    budget_usd: float,
    llm_client: LLMClient | None = None,
    traces_dir: str = "traces",
) -> OrchestratorResult:
    """Execute Discover workflow: Gaps (M7) -> Debate (M8) -> Validate survivors (M9-M11)."""
    traces: list[TraceRecordSchema] = []
    step_counter = 0
    total_cost = 0.0

    def add_trace(
        agent: str,
        kind: str,
        tool: str | None,
        inp: str,
        out: str,
        *,
        tokens_in: int = 0,
        tokens_out: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        nonlocal step_counter, total_cost
        step_counter += 1
        total_cost = round(total_cost + cost_usd, 6)
        traces.append(
            TraceRecordSchema(
                run_id=run_id,
                step_id=step_counter,
                agent=agent,
                kind=kind,
                tool=tool,
                input=inp[:400],
                output=out[:400],
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost_usd,
                latency_ms=1,
                ts=datetime.now(UTC),
            )
        )

    gaps = extract_gaps(db, niche_name=niche_wish)
    q = niche_wish or " ".join(profile.interests) or "devtools"
    hits = hybrid_search(db, query=q, top_k=10)
    evidence = [h.evidence for h in hits]
    add_trace("analyst", "tool_call", "extract_gaps", niche_wish or "general", f"gaps={len(gaps)}")

    over_budget, reason = check_budget_approval(
        current_cost_usd=total_cost,
        estimated_next_cost_usd=0.02,
        budget_usd=budget_usd,
    )
    if over_budget:
        add_trace("orchestrator", "decision", "budget_gate", str(budget_usd), reason)
        _write_trace_jsonl(run_id, traces, traces_dir=traces_dir)
        return OrchestratorResult(
            status="awaiting_approval",
            traces=traces,
            total_cost_usd=total_cost,
            pending_approval_action="ideation_and_validation",
            pending_approval_cost_usd=0.02,
        )

    debate = run_ideation_debate(
        profile=profile,
        gaps=gaps,
        evidence=evidence,
        niche_wish=niche_wish,
        max_ideas=max_ideas,
        max_rounds=3,
        llm_client=llm_client,
    )
    add_trace(
        "ideation_debate",
        "llm_call",
        "debate_loop",
        f"rounds={debate.rounds_run}",
        f"survivors={len(debate.survivors)} dropped={len(debate.dropped_titles)}",
        tokens_in=debate.tokens_in,
        tokens_out=debate.tokens_out,
        cost_usd=debate.total_cost_usd,
    )

    validated: list[tuple[ProposedIdea, VerdictResponse]] = []
    for idx, idea in enumerate(debate.survivors):
        sub = run_validate_workflow(
            db,
            run_id=run_id,
            idea_id=f"disc_{run_id}_{idx}",
            version=1,
            title=idea.title,
            description=idea.description,
            profile=profile,
            estimated_hours=idea.estimated_hours,
            budget_usd=max(0.0, budget_usd - total_cost),
            llm_client=llm_client,
            traces_dir=traces_dir,
            estimated_llm_step_cost=0.0,
        )
        traces.extend(sub.traces)
        total_cost = round(total_cost + sub.total_cost_usd, 6)
        if sub.verdict is not None:
            validated.append((idea, sub.verdict))

    validated.sort(key=lambda pair: pair[1].score, reverse=True)
    _write_trace_jsonl(run_id, traces, traces_dir=traces_dir)
    return OrchestratorResult(
        status="completed",
        discovered_ideas=validated,
        traces=traces,
        total_cost_usd=total_cost,
    )


def incremental_rerun_feasibility(
    *,
    previous_scores: list[DimensionScoreSchema],
    new_feasibility_score: DimensionScoreSchema,
    new_available_hours: float,
    estimated_hours: float,
    n_sources: int,
    n_platforms: int,
    idea_id: str,
    version: int,
    run_id: str,
    profile: StudentProfileOut,
) -> VerdictResponse:
    """Re-run only Feasibility + M11 without re-running external scorers (M3 incremental rerun)."""
    updated: list[DimensionScoreSchema] = []
    for s in previous_scores:
        if s.dimension == DimensionName.FEASIBILITY:
            updated.append(new_feasibility_score)
        else:
            updated.append(s)

    req = VerdictRequest(
        idea_id=idea_id,
        version=version,
        run_id=run_id,
        goal=profile.goal,
        scores=updated,
        gate_inputs=GateInputs(
            n_sources=n_sources,
            n_platforms=n_platforms,
            estimated_hours=estimated_hours,
            available_hours=new_available_hours,
        ),
    )
    return compute_verdict(req)
