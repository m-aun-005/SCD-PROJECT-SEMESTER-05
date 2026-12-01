from fastapi.testclient import TestClient
from services.common.schemas.profile import GoalType
from services.common.schemas.verdict import (
    ChallengeObjection,
    DimensionName,
    DimensionScoreSchema,
    GateInputs,
    StabilityLabel,
    VerdictLabel,
    VerdictRequest,
)
from services.verdict.app import app as verdict_app
from services.verdict.config_loader import load_verdict_config
from services.verdict.engine import compute_verdict, compute_what_if


def _make_scores(
    values: dict[DimensionName, float],
    confidences: dict[DimensionName, float] | None = None,
) -> list[DimensionScoreSchema]:
    confs = confidences or {d: 0.8 for d in DimensionName}
    return [
        DimensionScoreSchema(
            dimension=d,
            score=values[d],
            confidence=confs[d],
            evidence_ids=[f"card_1#c{idx}"],
            reason=f"Evidence-backed score for {d.value}",
        )
        for idx, d in enumerate(DimensionName)
    ]


def _default_gates(**overrides: object) -> GateInputs:
    base = {
        "n_sources": 5,
        "n_platforms": 3,
        "estimated_hours": 60.0,
        "available_hours": 120.0,
        "risk_blocker": None,
        "duplicate_product": None,
    }
    base.update(overrides)
    return GateInputs(**base)  # type: ignore[arg-type]


def test_worked_example_from_project_pdf() -> None:
    """Section 5.4 worked example: Portfolio 3.5/2.0/3.0/4.0/3.5/4.5 -> 70.5 GO BORDERLINE."""
    scores = _make_scores(
        {
            DimensionName.DEMAND_PAIN: 3.5,
            DimensionName.COMPETITION: 2.0,
            DimensionName.DIFFERENTIATION: 3.0,
            DimensionName.FEASIBILITY: 4.0,
            DimensionName.RISK: 3.5,
            DimensionName.LEARNING: 4.5,
        }
    )
    req = VerdictRequest(
        idea_id="idea_worked",
        version=1,
        run_id="run_worked",
        goal=GoalType.PORTFOLIO,
        scores=scores,
        gate_inputs=_default_gates(),
    )
    cfg = load_verdict_config()
    res = compute_verdict(req, config=cfg)

    assert res.score == 70.5
    assert res.verdict == VerdictLabel.GO
    assert res.stability == StabilityLabel.BORDERLINE
    assert any(
        f.perturbation == "weight:feasibility:-20%" and f.resulting_verdict == VerdictLabel.PIVOT
        for f in res.sensitivity.flips
    )

    # Step 3 of worked example: raise Competition 2.0 -> 3.0 -> 73.5, stable GO
    whatif = compute_what_if(req, dimension=DimensionName.COMPETITION, delta=1.0, config=cfg)
    assert whatif.applied is not None
    assert whatif.applied.score == 73.5
    assert whatif.applied.verdict == VerdictLabel.GO
    assert whatif.applied.stability == StabilityLabel.STABLE


def test_determinism_same_input_same_output() -> None:
    scores = _make_scores({d: 3.8 for d in DimensionName})
    req = VerdictRequest(
        idea_id="idea_det",
        goal=GoalType.STARTUP,
        scores=scores,
        gate_inputs=_default_gates(),
    )
    cfg = load_verdict_config()
    first = compute_verdict(req, config=cfg)
    second = compute_verdict(req, config=cfg)
    assert first.model_dump() == second.model_dump()


def test_evidence_hard_gate() -> None:
    scores = _make_scores({d: 4.8 for d in DimensionName})
    req = VerdictRequest(
        idea_id="idea_ev",
        goal=GoalType.STARTUP,
        scores=scores,
        gate_inputs=_default_gates(n_sources=2, n_platforms=2),
    )
    res = compute_verdict(req, config=load_verdict_config())
    assert res.gates.evidence == "fail"
    assert res.verdict == VerdictLabel.INSUFFICIENT_EVIDENCE


def test_evidence_gate_requires_two_platforms() -> None:
    scores = _make_scores({d: 4.8 for d in DimensionName})
    req = VerdictRequest(
        idea_id="idea_plat",
        goal=GoalType.STARTUP,
        scores=scores,
        gate_inputs=_default_gates(n_sources=5, n_platforms=1),
    )
    res = compute_verdict(req, config=load_verdict_config())
    assert res.gates.evidence == "fail"
    assert res.verdict == VerdictLabel.INSUFFICIENT_EVIDENCE


def test_feasibility_hard_gate() -> None:
    scores = _make_scores({d: 4.8 for d in DimensionName})
    req = VerdictRequest(
        idea_id="idea_feas",
        goal=GoalType.COURSE_PROJECT,
        scores=scores,
        gate_inputs=_default_gates(estimated_hours=150.0, available_hours=80.0),
    )
    res = compute_verdict(req, config=load_verdict_config())
    assert res.gates.feasibility == "fail"
    assert res.verdict == VerdictLabel.NO_GO
    assert "70.0h" in res.summary_reason


def test_risk_hard_gate() -> None:
    scores = _make_scores({d: 4.5 for d in DimensionName})
    req = VerdictRequest(
        idea_id="idea_risk",
        goal=GoalType.STARTUP,
        scores=scores,
        gate_inputs=_default_gates(risk_blocker="Violates medical data privacy law"),
    )
    res = compute_verdict(req, config=load_verdict_config())
    assert res.gates.risk == "fail"
    assert res.verdict == VerdictLabel.NO_GO
    assert "medical data privacy" in res.summary_reason


def test_duplicate_hard_gate_and_differentiation_exception() -> None:
    low_diff = _make_scores(
        {
            DimensionName.DEMAND_PAIN: 4.5,
            DimensionName.COMPETITION: 4.0,
            DimensionName.DIFFERENTIATION: 2.5,
            DimensionName.FEASIBILITY: 4.5,
            DimensionName.RISK: 4.5,
            DimensionName.LEARNING: 4.5,
        }
    )
    req_fail = VerdictRequest(
        idea_id="idea_dup",
        goal=GoalType.STARTUP,
        scores=low_diff,
        gate_inputs=_default_gates(duplicate_product="Notion"),
    )
    res_fail = compute_verdict(req_fail, config=load_verdict_config())
    assert res_fail.gates.duplicate == "fail"
    assert res_fail.verdict == VerdictLabel.NO_GO
    assert "Notion" in res_fail.summary_reason

    high_diff = _make_scores(
        {
            DimensionName.DEMAND_PAIN: 4.5,
            DimensionName.COMPETITION: 4.0,
            DimensionName.DIFFERENTIATION: 3.0,
            DimensionName.FEASIBILITY: 4.5,
            DimensionName.RISK: 4.5,
            DimensionName.LEARNING: 4.5,
        }
    )
    req_pass = VerdictRequest(
        idea_id="idea_dup_ok",
        goal=GoalType.STARTUP,
        scores=high_diff,
        gate_inputs=_default_gates(duplicate_product="Notion"),
    )
    res_pass = compute_verdict(req_pass, config=load_verdict_config())
    assert res_pass.gates.duplicate == "pass"
    assert res_pass.verdict == VerdictLabel.GO


def test_confidence_formula_and_threshold() -> None:
    low_conf = _make_scores(
        {d: 4.5 for d in DimensionName},
        confidences={d: 0.25 for d in DimensionName},
    )
    # 0.7 * 0.25 + 0.3 * min(1, 3/5) = 0.175 + 0.18 = 0.355 < 0.5
    req = VerdictRequest(
        idea_id="idea_conf",
        goal=GoalType.PORTFOLIO,
        scores=low_conf,
        gate_inputs=_default_gates(n_sources=3, n_platforms=2),
    )
    res = compute_verdict(req, config=load_verdict_config())
    assert abs(res.confidence - 0.355) < 1e-4
    assert res.verdict == VerdictLabel.INSUFFICIENT_EVIDENCE


def test_score_boundaries_and_floor_rules() -> None:
    cfg = load_verdict_config()
    # Floor breach on first 5 dimensions -> PIVOT even if weighted score >= 70
    floor_breach_scores = _make_scores(
        {
            DimensionName.DEMAND_PAIN: 4.5,
            DimensionName.COMPETITION: 4.5,
            DimensionName.DIFFERENTIATION: 4.5,
            DimensionName.FEASIBILITY: 4.5,
            DimensionName.RISK: 1.4,
            DimensionName.LEARNING: 4.5,
        }
    )
    res_floor = compute_verdict(
        VerdictRequest(
            idea_id="idea_floor",
            goal=GoalType.PORTFOLIO,
            scores=floor_breach_scores,
            gate_inputs=_default_gates(),
        ),
        config=cfg,
    )
    assert res_floor.score >= 70.0
    assert res_floor.verdict == VerdictLabel.PIVOT
    assert res_floor.weakest_dimension == DimensionName.RISK

    # Learning (6th dimension) < 1.5 does NOT trigger floor breach
    learning_low_scores = _make_scores(
        {
            DimensionName.DEMAND_PAIN: 4.5,
            DimensionName.COMPETITION: 4.5,
            DimensionName.DIFFERENTIATION: 4.5,
            DimensionName.FEASIBILITY: 4.5,
            DimensionName.RISK: 4.5,
            DimensionName.LEARNING: 1.0,
        }
    )
    res_learn = compute_verdict(
        VerdictRequest(
            idea_id="idea_learn",
            goal=GoalType.STARTUP,
            scores=learning_low_scores,
            gate_inputs=_default_gates(),
        ),
        config=cfg,
    )
    assert res_learn.verdict == VerdictLabel.GO

    # Score < 50 -> NO-GO
    low_scores = _make_scores({d: 2.0 for d in DimensionName})
    res_nogo = compute_verdict(
        VerdictRequest(
            idea_id="idea_low",
            goal=GoalType.STARTUP,
            scores=low_scores,
            gate_inputs=_default_gates(),
        ),
        config=cfg,
    )
    assert res_nogo.score == 40.0
    assert res_nogo.verdict == VerdictLabel.NO_GO


def test_challenge_penalties_capped_and_unsupported_ignored() -> None:
    scores = _make_scores({d: 4.0 for d in DimensionName})
    objections = [
        # Three accepted objections on demand_pain -> score capped at -1.0 (4.0 -> 3.0), conf -0.2
        ChallengeObjection(
            dimension=DimensionName.DEMAND_PAIN,
            claim="Users do not pay for this",
            evidence_ids=["card_9#c0"],
            critic_accepted=True,
        ),
        ChallengeObjection(
            dimension=DimensionName.DEMAND_PAIN,
            claim="Low retention in niche",
            evidence_ids=["card_10#c1"],
            critic_accepted=True,
        ),
        ChallengeObjection(
            dimension=DimensionName.DEMAND_PAIN,
            claim="Third objection should not exceed 1.0 cap",
            evidence_ids=["card_11#c0"],
            critic_accepted=True,
        ),
        # Unsupported objection -> ignored
        ChallengeObjection(
            dimension=DimensionName.FEASIBILITY,
            claim="Too hard without evidence",
            evidence_ids=[],
            critic_accepted=True,
        ),
        ChallengeObjection(
            dimension=DimensionName.RISK,
            claim="Critic rejected",
            evidence_ids=["card_12#c0"],
            critic_accepted=False,
        ),
    ]
    req = VerdictRequest(
        idea_id="idea_chal",
        goal=GoalType.STARTUP,
        scores=scores,
        gate_inputs=_default_gates(),
        challenge_objections=objections,
    )
    res = compute_verdict(req, config=load_verdict_config())
    score_map = {s.dimension: s for s in res.scores}
    assert score_map[DimensionName.DEMAND_PAIN].score == 3.0
    assert score_map[DimensionName.FEASIBILITY].score == 4.0
    assert score_map[DimensionName.RISK].score == 4.0


def test_verdict_service_http_endpoints() -> None:
    client = TestClient(verdict_app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200

    req = VerdictRequest(
        idea_id="idea_http",
        goal=GoalType.PORTFOLIO,
        scores=_make_scores(
            {
                DimensionName.DEMAND_PAIN: 3.5,
                DimensionName.COMPETITION: 2.0,
                DimensionName.DIFFERENTIATION: 3.0,
                DimensionName.FEASIBILITY: 4.0,
                DimensionName.RISK: 3.5,
                DimensionName.LEARNING: 4.5,
            }
        ),
        gate_inputs=_default_gates(),
    )
    resp = client.post("/verdict", json=req.model_dump(mode="json"))
    assert resp.status_code == 200
    data = resp.json()
    assert data["score"] == 70.5
    assert data["verdict"] == "GO"
    assert data["stability"] == "BORDERLINE"

    whatif_resp = client.post(
        "/whatif",
        json={
            "verdict_request": req.model_dump(mode="json"),
            "dimension": "competition",
            "delta": 1.0,
        },
    )
    assert whatif_resp.status_code == 200
    assert whatif_resp.json()["applied"]["stability"] == "STABLE"
