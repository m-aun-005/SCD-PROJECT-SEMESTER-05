from __future__ import annotations

from collections import defaultdict

from services.common.schemas.verdict import (
    ALL_DIMENSIONS,
    FIRST_FIVE_DIMENSIONS,
    ChallengeObjection,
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
    WhatIfResponse,
)
from services.verdict.config_loader import VerdictConfig, load_verdict_config


def _apply_challenges(
    scores: list[DimensionScoreSchema],
    objections: list[ChallengeObjection],
    cfg: VerdictConfig,
) -> list[DimensionScoreSchema]:
    """Apply critic-accepted, evidence-backed objections with per-dimension penalty caps."""
    if not objections:
        return [s.model_copy(deep=True) for s in scores]

    score_penalties: dict[DimensionName, float] = defaultdict(float)
    conf_penalties: dict[DimensionName, float] = defaultdict(float)

    for obj in objections:
        if not obj.critic_accepted or not obj.evidence_ids:
            continue
        current = score_penalties[obj.dimension]
        if current < cfg.max_score_penalty_per_dimension:
            added = min(
                cfg.score_penalty_per_objection,
                cfg.max_score_penalty_per_dimension - current,
            )
            score_penalties[obj.dimension] = current + added
            conf_penalties[obj.dimension] += cfg.confidence_penalty_per_objection

    adjusted: list[DimensionScoreSchema] = []
    for item in scores:
        copy = item.model_copy(deep=True)
        if item.dimension in score_penalties:
            copy.score = round(max(0.0, copy.score - score_penalties[item.dimension]), 4)
            copy.confidence = round(max(0.0, copy.confidence - conf_penalties[item.dimension]), 4)
        adjusted.append(copy)
    return adjusted


def _evaluate_gates(
    gate_inputs: GateInputs,
    score_map: dict[DimensionName, DimensionScoreSchema],
    cfg: VerdictConfig,
) -> tuple[GateResults, VerdictLabel | None, str]:
    """Check all four hard gates in priority order (Project.pdf §5.2)."""
    evidence_ok = (
        gate_inputs.n_sources >= cfg.min_sources
        and gate_inputs.n_platforms >= cfg.min_platforms
    )
    feasibility_ok = gate_inputs.estimated_hours <= gate_inputs.available_hours
    named_blocker = bool(gate_inputs.risk_blocker and gate_inputs.risk_blocker.strip())
    risk_score = score_map[DimensionName.RISK].score
    # Only a confident, evidence-backed low risk score is a blocker: an abstained risk scorer
    # (score 0, confidence 0) means "unknown", which must lead to abstaining, not NO-GO.
    score_blocker = (
        risk_score <= cfg.risk_score_blocker_max
        and score_map[DimensionName.RISK].confidence >= cfg.min_confidence
    )
    risk_ok = not named_blocker and not score_blocker

    diff_score = score_map[DimensionName.DIFFERENTIATION].score
    has_dup = bool(gate_inputs.duplicate_product and gate_inputs.duplicate_product.strip())
    duplicate_ok = (not has_dup) or (diff_score >= cfg.min_differentiation_for_duplicate)

    reasons: list[str] = []
    failing_verdict: VerdictLabel | None = None
    primary_reason = ""

    if not evidence_ok:
        msg = (
            f"Insufficient evidence: requires >= {cfg.min_sources} independent sources "
            f"across >= {cfg.min_platforms} platforms "
            f"(got {gate_inputs.n_sources} sources on {gate_inputs.n_platforms} platforms)."
        )
        reasons.append(msg)
        failing_verdict = VerdictLabel.INSUFFICIENT_EVIDENCE
        primary_reason = msg

    if not feasibility_ok:
        gap = round(gate_inputs.estimated_hours - gate_inputs.available_hours, 2)
        msg = (
            f"Feasibility gate failed: estimated {gate_inputs.estimated_hours:.1f}h exceeds "
            f"available {gate_inputs.available_hours:.1f}h by {gap:.1f}h."
        )
        reasons.append(msg)
        if failing_verdict is None:
            failing_verdict = VerdictLabel.NO_GO
            primary_reason = msg

    if not risk_ok:
        if named_blocker:
            msg = f"Risk gate failed: legal or safety blocker '{gate_inputs.risk_blocker}'."
        else:
            msg = (
                f"Risk gate failed: risk score {risk_score:.2f} <= "
                f"{cfg.risk_score_blocker_max:.1f} means a serious legal, privacy or safety "
                "exposure without clear mitigation."
            )
        reasons.append(msg)
        if failing_verdict is None:
            failing_verdict = VerdictLabel.NO_GO
            primary_reason = msg

    if not duplicate_ok:
        msg = (
            f"Duplicate gate failed: existing product '{gate_inputs.duplicate_product}' "
            f"serves the same user and differentiation ({diff_score:.2f}) < "
            f"{cfg.min_differentiation_for_duplicate:.1f}."
        )
        reasons.append(msg)
        if failing_verdict is None:
            failing_verdict = VerdictLabel.NO_GO
            primary_reason = msg

    results = GateResults(
        evidence="pass" if evidence_ok else "fail",
        feasibility="pass" if feasibility_ok else "fail",
        risk="pass" if risk_ok else "fail",
        duplicate="pass" if duplicate_ok else "fail",
        reasons=reasons,
    )
    return results, failing_verdict, primary_reason


def _weighted_score(
    score_map: dict[DimensionName, DimensionScoreSchema],
    weights: dict[str, float],
) -> float:
    weighted_sum = sum(weights[dim.value] * score_map[dim].score for dim in DimensionName)
    return round(weighted_sum / 5.0, 2)


def _overall_confidence(
    scores: list[DimensionScoreSchema],
    n_sources: int,
) -> float:
    mean_conf = sum(s.confidence for s in scores) / len(scores)
    source_factor = min(1.0, n_sources / 5.0)
    return round(0.7 * mean_conf + 0.3 * source_factor, 4)


def _is_abstained(score: DimensionScoreSchema, cfg: VerdictConfig) -> bool:
    """The scorer gave no evidence-backed score (abstained, failed call or invalid output)."""
    return not score.evidence_ids and score.confidence < cfg.min_confidence


def _classify_score(
    weighted_score: float,
    score_map: dict[DimensionName, DimensionScoreSchema],
    weights: dict[str, float],
    cfg: VerdictConfig,
) -> tuple[VerdictLabel, DimensionName, bool]:
    floor_breached = any(score_map[d].score < cfg.floor for d in FIRST_FIVE_DIMENSIONS)

    # Weakest dimension across first 5 if floor breached, else across all 6 (tie-break by weight)
    pool = FIRST_FIVE_DIMENSIONS if floor_breached else tuple(DimensionName)
    weakest = min(pool, key=lambda d: (score_map[d].score, -weights[d.value]))

    if weighted_score >= cfg.t_go and not floor_breached:
        return VerdictLabel.GO, weakest, False
    if weighted_score >= cfg.t_no:
        return VerdictLabel.PIVOT, weakest, floor_breached
    return VerdictLabel.NO_GO, weakest, floor_breached


def _redistribute_weights(
    base_weights: dict[str, float],
    target_dim: str,
    factor: float,
) -> dict[str, float]:
    """Adjust target_dim weight by factor (e.g. 1.2 or 0.8) and share diff proportionally."""
    old_w = base_weights[target_dim]
    new_w = old_w * factor
    diff = new_w - old_w
    other_sum = sum(v for k, v in base_weights.items() if k != target_dim)

    adjusted: dict[str, float] = {}
    for k, v in base_weights.items():
        if k == target_dim:
            adjusted[k] = new_w
        else:
            adjusted[k] = v - diff * (v / other_sum)
    return adjusted


def _run_sensitivity(
    base_verdict: VerdictLabel,
    score_map: dict[DimensionName, DimensionScoreSchema],
    weights: dict[str, float],
    gate_inputs: GateInputs,
    cfg: VerdictConfig,
) -> tuple[StabilityLabel, SensitivitySummary]:
    """Run 14 perturbations (12 weight +/-20% + 2 least-confident score +/-1)."""
    flips: list[SensitivityFlip] = []
    runs = 0

    # 1. Each weight +/- 20%
    for dim in DimensionName:
        for direction, factor in (
            ("+", 1.0 + cfg.sensitivity_weight_delta_pct),
            ("-", 1.0 - cfg.sensitivity_weight_delta_pct),
        ):
            runs += 1
            pert_weights = _redistribute_weights(weights, dim.value, factor)
            pert_score = _weighted_score(score_map, pert_weights)
            pert_verdict, _, _ = _classify_score(pert_score, score_map, pert_weights, cfg)
            if pert_verdict != base_verdict:
                pct = int(cfg.sensitivity_weight_delta_pct * 100)
                flips.append(
                    SensitivityFlip(
                        perturbation=f"weight:{dim.value}:{direction}{pct}%",
                        resulting_verdict=pert_verdict,
                        resulting_score=pert_score,
                    )
                )

    # 2. Least-confident dimension score +/- 1.0
    least_conf_dim = min(
        ALL_DIMENSIONS,
        key=lambda d: (score_map[d].confidence, score_map[d].score),
    )
    for direction, delta in (
        ("+", cfg.sensitivity_score_delta),
        ("-", -cfg.sensitivity_score_delta),
    ):
        runs += 1
        pert_map = {k: v.model_copy(deep=True) for k, v in score_map.items()}
        pert_map[least_conf_dim].score = round(
            min(5.0, max(0.0, pert_map[least_conf_dim].score + delta)), 4
        )
        _, gate_fail, _ = _evaluate_gates(gate_inputs, pert_map, cfg)
        pert_score = _weighted_score(pert_map, weights)
        if gate_fail is not None:
            pert_verdict = gate_fail
        else:
            pert_verdict, _, _ = _classify_score(pert_score, pert_map, weights, cfg)
        if pert_verdict != base_verdict:
            flips.append(
                SensitivityFlip(
                    perturbation=f"score:{least_conf_dim.value}:{direction}{cfg.sensitivity_score_delta:g}",
                    resulting_verdict=pert_verdict,
                    resulting_score=pert_score,
                )
            )

    stability = StabilityLabel.BORDERLINE if flips else StabilityLabel.STABLE
    return stability, SensitivitySummary(runs=runs, flipped=len(flips), flips=flips)


def _find_what_would_make_go(
    baseline_verdict: VerdictLabel,
    baseline_stability: StabilityLabel,
    score_map: dict[DimensionName, DimensionScoreSchema],
    weights: dict[str, float],
    gate_inputs: GateInputs,
    cfg: VerdictConfig,
) -> list[WhatIfOption]:
    """Identify minimal single-dimension changes that reach GO (or stabilize BORDERLINE GO)."""
    if baseline_verdict == VerdictLabel.GO and baseline_stability == StabilityLabel.STABLE:
        return []

    if baseline_verdict == VerdictLabel.INSUFFICIENT_EVIDENCE:
        return []

    # Check if blocked by feasibility or risk gates (differentiation can resolve duplicate)
    if gate_inputs.estimated_hours > gate_inputs.available_hours:
        return []
    if gate_inputs.risk_blocker and gate_inputs.risk_blocker.strip():
        return []

    options: list[WhatIfOption] = []
    candidate_deltas = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0]

    for dim in DimensionName:
        orig_score = score_map[dim].score
        for delta in candidate_deltas:
            new_val = min(5.0, orig_score + delta)
            actual_delta = round(new_val - orig_score, 2)
            if actual_delta <= 0:
                continue

            trial_map = {k: v.model_copy(deep=True) for k, v in score_map.items()}
            trial_map[dim].score = new_val
            _, gate_fail, _ = _evaluate_gates(gate_inputs, trial_map, cfg)
            if gate_fail is not None:
                continue

            trial_score = _weighted_score(trial_map, weights)
            trial_verdict, _, _ = _classify_score(trial_score, trial_map, weights, cfg)
            trial_stability, _ = _run_sensitivity(
                trial_verdict, trial_map, weights, gate_inputs, cfg
            )

            improves_to_go = (
                baseline_verdict != VerdictLabel.GO and trial_verdict == VerdictLabel.GO
            )
            stabilizes_go = (
                baseline_verdict == VerdictLabel.GO
                and baseline_stability == StabilityLabel.BORDERLINE
                and trial_verdict == VerdictLabel.GO
                and trial_stability == StabilityLabel.STABLE
            )
            improves_nogo_to_pivot = (
                baseline_verdict == VerdictLabel.NO_GO and trial_verdict == VerdictLabel.PIVOT
            )

            if improves_to_go or stabilizes_go or improves_nogo_to_pivot:
                options.append(
                    WhatIfOption(
                        dimension=dim,
                        delta=actual_delta,
                        change=f"Raise {dim.value} from {orig_score:.1f} to {new_val:.1f}",
                        new_score=trial_score,
                        new_verdict=trial_verdict,
                        new_stability=trial_stability,
                    )
                )
                break  # keep minimal delta per dimension

    # Prefer options achieving GO + STABLE, then smallest delta, then highest resulting score
    options.sort(
        key=lambda o: (
            0 if o.new_verdict == VerdictLabel.GO else 1,
            0 if o.new_stability == StabilityLabel.STABLE else 1,
            o.delta,
            -o.new_score,
        )
    )
    return options[:3]


def compute_verdict(
    request: VerdictRequest,
    config: VerdictConfig | None = None,
) -> VerdictResponse:
    """Pure, deterministic M11 verdict computation (zero LLM calls)."""
    cfg = config or load_verdict_config(overrides=request.config_overrides)
    weights = cfg.weights[request.goal.value]

    adjusted_scores = _apply_challenges(request.scores, request.challenge_objections, cfg)
    score_map = {s.dimension: s for s in adjusted_scores}

    gate_results, gate_verdict, gate_reason = _evaluate_gates(
        request.gate_inputs, score_map, cfg
    )
    weighted = _weighted_score(score_map, weights)
    confidence = _overall_confidence(adjusted_scores, request.gate_inputs.n_sources)

    thresholds_dict = {"T_go": cfg.t_go, "T_no": cfg.t_no, "floor": cfg.floor}
    versions = VerdictVersions(
        engine=cfg.engine_version,
        rubrics=cfg.rubric_bundle_version,
        profile_weights=cfg.profile_weights_version,
    )

    if gate_verdict is not None:
        return VerdictResponse(
            idea_id=request.idea_id,
            version=request.version,
            run_id=request.run_id,
            verdict=gate_verdict,
            stability=StabilityLabel.STABLE,
            score=weighted,
            confidence=confidence,
            gates=gate_results,
            weights=weights,
            thresholds=thresholds_dict,
            scores=adjusted_scores,
            weakest_dimension=min(ALL_DIMENSIONS, key=lambda d: score_map[d].score),
            what_would_make_go=_find_what_would_make_go(
                gate_verdict,
                StabilityLabel.STABLE,
                score_map,
                weights,
                request.gate_inputs,
                cfg,
            ),
            sensitivity=SensitivitySummary(runs=0, flipped=0, flips=[]),
            versions=versions,
            summary_reason=gate_reason,
        )

    mean_dim_conf = round(sum(s.confidence for s in adjusted_scores) / len(adjusted_scores), 4)
    # A scorer that abstained (no evidence, low confidence) left its dimension unknown. Its 0 must
    # not breach the floor as if the idea were weak there: abstain instead (ADR-0005).
    abstained = [d for d in FIRST_FIVE_DIMENSIONS if _is_abstained(score_map[d], cfg)]
    if (
        confidence < cfg.min_confidence
        or mean_dim_conf < cfg.min_mean_dimension_confidence
        or abstained
    ):
        if confidence < cfg.min_confidence:
            reason = (
                f"Overall confidence {confidence:.2f} is below minimum threshold "
                f"{cfg.min_confidence:.2f}; abstaining instead of guessing."
            )
        elif abstained:
            names = ", ".join(d.value for d in abstained)
            reason = (
                f"No evidence-backed score for {names}: the scorer abstained, so the system "
                "abstains instead of guessing. Add evidence or re-run the validation."
            )
        else:
            reason = (
                f"The scorers' mean confidence {mean_dim_conf:.2f} is below "
                f"{cfg.min_mean_dimension_confidence:.2f}: the evidence is too thin or conflicting "
                "to score reliably, so the system abstains instead of guessing."
            )
        return VerdictResponse(
            idea_id=request.idea_id,
            version=request.version,
            run_id=request.run_id,
            verdict=VerdictLabel.INSUFFICIENT_EVIDENCE,
            stability=StabilityLabel.STABLE,
            score=weighted,
            confidence=confidence,
            gates=gate_results,
            weights=weights,
            thresholds=thresholds_dict,
            scores=adjusted_scores,
            weakest_dimension=min(ALL_DIMENSIONS, key=lambda d: score_map[d].confidence),
            what_would_make_go=[],
            sensitivity=SensitivitySummary(runs=0, flipped=0, flips=[]),
            versions=versions,
            summary_reason=reason,
        )

    verdict, weakest, floor_breached = _classify_score(weighted, score_map, weights, cfg)
    stability, sensitivity = _run_sensitivity(
        verdict, score_map, weights, request.gate_inputs, cfg
    )
    what_if = _find_what_would_make_go(
        verdict, stability, score_map, weights, request.gate_inputs, cfg
    )

    if verdict == VerdictLabel.GO:
        summary_reason = (
            f"Weighted score {weighted:.1f} >= {cfg.t_go:.0f} with all gates passing "
            f"({stability.value})."
        )
    elif verdict == VerdictLabel.PIVOT:
        if floor_breached:
            summary_reason = (
                f"Dimension '{weakest.value}' ({score_map[weakest].score:.2f}) is below floor "
                f"{cfg.floor:.1f}; pivot recommended."
            )
        else:
            summary_reason = (
                f"Weighted score {weighted:.1f} is between {cfg.t_no:.0f} and {cfg.t_go:.0f}; "
                f"strengthen '{weakest.value}'."
            )
    else:
        summary_reason = (
            f"Weighted score {weighted:.1f} < {cfg.t_no:.0f}; weakest dimension is "
            f"'{weakest.value}'."
        )

    return VerdictResponse(
        idea_id=request.idea_id,
        version=request.version,
        run_id=request.run_id,
        verdict=verdict,
        stability=stability,
        score=weighted,
        confidence=confidence,
        gates=gate_results,
        weights=weights,
        thresholds=thresholds_dict,
        scores=adjusted_scores,
        weakest_dimension=weakest,
        what_would_make_go=what_if,
        sensitivity=sensitivity,
        versions=versions,
        summary_reason=summary_reason,
    )


def compute_what_if(
    request: VerdictRequest,
    dimension: DimensionName | None = None,
    delta: float | None = None,
    config: VerdictConfig | None = None,
) -> WhatIfResponse:
    """Compute baseline verdict, minimal changes, and optionally apply a specific delta."""
    cfg = config or load_verdict_config(overrides=request.config_overrides)
    baseline = compute_verdict(request, config=cfg)

    applied: VerdictResponse | None = None
    if dimension is not None and delta is not None:
        modified = request.model_copy(deep=True)
        modified.version = request.version + 1
        for item in modified.scores:
            if item.dimension == dimension:
                item.score = round(min(5.0, max(0.0, item.score + delta)), 4)
        applied = compute_verdict(modified, config=cfg)

    return WhatIfResponse(
        baseline=baseline,
        applied=applied,
        candidates=baseline.what_would_make_go,
    )
