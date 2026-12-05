from dataclasses import dataclass, field

from services.analyst.analyzer import NicheGap
from services.common.llm.client import LLMClient, load_prompt_template
from services.common.schemas.knowledge import EvidenceItemSchema
from services.common.schemas.profile import StudentProfileOut
from services.critic.guardrails import (
    ClaimInput,
    sanitize_evidence_for_prompt,
    verify_claims,
)


@dataclass
class ProposedIdea:
    title: str
    description: str
    target_user: str
    niche: str
    estimated_hours: float
    gap_evidence_ids: list[str]
    objections: list[str] = field(default_factory=list)


@dataclass
class DebateSummary:
    survivors: list[ProposedIdea]
    dropped_titles: list[str]
    rounds_run: int
    total_cost_usd: float
    tokens_in: int
    tokens_out: int


def run_ideation_debate(
    *,
    profile: StudentProfileOut,
    gaps: list[NicheGap],
    evidence: list[EvidenceItemSchema],
    niche_wish: str | None = None,
    constraints: str | None = None,
    max_ideas: int = 3,
    max_rounds: int = 3,
    llm_client: LLMClient | None = None,
) -> DebateSummary:
    """Run Ideator -> Gap Analyst -> Skeptic + Critic debate up to 3 rounds."""
    llm = llm_client or LLMClient()
    bounded_rounds = min(3, max(1, max_rounds))
    sanitized_ev, _, valid_ids = sanitize_evidence_for_prompt(evidence)
    gap_ev_ids = {eid for g in gaps for eid in g.evidence_ids}
    all_valid_ids = valid_ids | gap_ev_ids

    total_cost = 0.0
    total_in = 0
    total_out = 0

    gap_lines = "\n".join(
        f"- [{g.niche}] {g.gap_summary} (evidence: {g.evidence_ids})" for g in gaps[:6]
    )

    ideator_sys = load_prompt_template("ideator")
    ideator_user = (
        f"STUDENT PROFILE: goal={profile.goal.value}, skills={profile.skills}, "
        f"available_hours={profile.total_available_hours}, interests={profile.interests}\n"
        f"NICHE REQUEST: {niche_wish or 'general'}\n"
        f"MAX IDEAS: {max_ideas}\n"
        f"STUDENT CONSTRAINTS (every idea must respect them): {constraints or 'none'}\n"
        f"NICHE GAPS:\n{gap_lines or '(none)'}\n"
        f"EVIDENCE:\n{sanitized_ev or '(none)'}"
    )

    resp = llm.chat(system_prompt=ideator_sys, user_prompt=ideator_user, json_mode=True)
    total_cost += resp.cost_usd
    total_in += resp.tokens_in
    total_out += resp.tokens_out

    candidates: list[ProposedIdea] = []
    raw_ideas = (resp.parsed_json or {}).get("ideas", [])
    if isinstance(raw_ideas, list):
        for item in raw_ideas[:max_ideas]:
            if not isinstance(item, dict):
                continue
            ev_ids = [str(x) for x in item.get("gap_evidence_ids", [])]
            checked = verify_claims(
                [ClaimInput(claim=str(item.get("title", "")), evidence_ids=ev_ids)],
                valid_evidence_ids=all_valid_ids,
                allow_profile_ids=False,
            )[0]
            if not checked.supported:
                continue  # Every generated idea must cite valid gap evidence
            candidates.append(
                ProposedIdea(
                    title=str(item.get("title", "Untitled Idea"))[:200],
                    description=str(item.get("description", ""))[:2000],
                    target_user=str(item.get("target_user", "students/devs"))[:200],
                    niche=str(item.get("niche", niche_wish or "devtools"))[:64],
                    estimated_hours=float(item.get("estimated_hours", 40.0)),
                    gap_evidence_ids=checked.valid_evidence_ids,
                )
            )

    # Gap Analyst enrichment: attach matching gap evidence IDs if available
    for cand in candidates:
        for g in gaps:
            if g.niche.lower() == cand.niche.lower():
                for eid in g.evidence_ids:
                    if eid not in cand.gap_evidence_ids:
                        cand.gap_evidence_ids.append(eid)

    dropped: list[str] = []
    skeptic_sys = load_prompt_template("skeptic")
    rounds_run = 0

    for _round in range(bounded_rounds):
        if not candidates:
            break
        rounds_run += 1
        cand_text = "\n".join(
            f"- {c.title}: {c.description} (evidence: {c.gap_evidence_ids})" for c in candidates
        )
        s_resp = llm.chat(
            system_prompt=skeptic_sys,
            user_prompt=(
                f"STUDENT CONSTRAINTS: {constraints or 'none'}\nCANDIDATES:\n{cand_text}\n"
                f"EVIDENCE:\n{sanitized_ev or '(none)'}"
            ),
            json_mode=True,
        )
        total_cost += s_resp.cost_usd
        total_in += s_resp.tokens_in
        total_out += s_resp.tokens_out

        raw_objs = (s_resp.parsed_json or {}).get("objections", [])
        if not isinstance(raw_objs, list) or not raw_objs:
            break  # Converged cleanly

        fatal_titles: set[str] = set()
        for obj in raw_objs:
            if not isinstance(obj, dict):
                continue
            claim = str(obj.get("claim", ""))
            obj_ev = [str(x) for x in obj.get("evidence_ids", [])]
            check = verify_claims(
                [ClaimInput(claim=claim, evidence_ids=obj_ev)],
                valid_evidence_ids=all_valid_ids,
                allow_profile_ids=False,
            )[0]
            if not check.supported:
                continue  # Critic discards unsupported objections
            target = str(obj.get("idea_title", "")).strip().lower()
            for c in candidates:
                if c.title.lower() == target:
                    c.objections.append(f"{claim} ({check.valid_evidence_ids})")
                    if bool(obj.get("fatal", False)):
                        fatal_titles.add(c.title)

        if fatal_titles:
            surviving: list[ProposedIdea] = []
            for c in candidates:
                if c.title in fatal_titles:
                    dropped.append(c.title)
                else:
                    surviving.append(c)
            candidates = surviving
        else:
            break

    return DebateSummary(
        survivors=candidates,
        dropped_titles=dropped,
        rounds_run=rounds_run,
        total_cost_usd=round(total_cost, 6),
        tokens_in=total_in,
        tokens_out=total_out,
    )
