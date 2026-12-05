import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from eval.verdict.tune_and_eval import evaluate_labelled_set
from fastapi.testclient import TestClient
from services.agentops.app import app as agentops_app
from services.agentops.replay import replay_run
from services.agentops.tracker import append_trace_record
from services.common.config import get_settings
from services.common.database import Base, get_engine, reset_db_engine
from services.common.schemas.idea_run import TraceRecordSchema


def test_m13_trace_replay_drift_dashboard_and_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "agentops.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()
    reset_db_engine(db_url)

    import services.common.models  # noqa: F401

    Base.metadata.create_all(bind=get_engine())

    # Test trace append + offline replay
    traces_dir = str(tmp_path / "traces")
    rec = TraceRecordSchema(
        run_id="run_ops_1",
        step_id=1,
        agent="demand_pain_scorer",
        kind="llm_call",
        tool="score_rubric",
        input="LogSniff",
        output="score=4.0",
        tokens_in=400,
        tokens_out=90,
        cost_usd=0.0002,
        latency_ms=320,
        model="llama-3.3-70b-versatile",
        ts=datetime.now(UTC),
    )
    append_trace_record(rec, traces_dir=traces_dir)
    replayed = replay_run("run_ops_1", traces_dir=traces_dir)
    assert replayed["found"] is True
    assert replayed["steps"] == 1
    assert replayed["total_tokens"] == 490

    # A scorer that fell back to the hosted model and a sanitizer step that blocked injections
    for step_id, agent, output in (
        (2, "risk_scorer", "abstained=False fallback_used=True"),
        (3, "critic", "blocked_injections=2"),
    ):
        append_trace_record(
            rec.model_copy(update={"step_id": step_id, "agent": agent, "output": output}),
            traces_dir=traces_dir,
        )

    client = TestClient(agentops_app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/drift").status_code == 200
    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert dashboard.json()["fallbacks_total"] == 1
    assert dashboard.json()["blocked_injections_total"] == 2
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "idea_validator_verdicts_total" in metrics.text
    assert "idea_validator_fallbacks_total 1" in metrics.text
    assert "idea_validator_blocked_injections_total 2" in metrics.text

    page = client.get("/dashboard/page")
    assert page.status_code == 200
    assert "text/html" in page.headers["content-type"]
    assert "blocked injections" in page.text and "run_ops_1" in page.text
    drift_page = client.get("/drift/page")
    assert drift_page.status_code == 200 and "Drift report" in drift_page.text
    trace_page = client.get("/runs/run_ops_1/trace/page")
    assert trace_page.status_code == 200
    assert "demand_pain_scorer" in trace_page.text and "3 steps" in trace_page.text

    reset_db_engine()
    get_settings.cache_clear()


def _base_case(idea_id: str, verdict: str, split: str = "tune", **over: object) -> dict:
    case: dict = {
        "idea_id": idea_id, "human_verdict": verdict, "goal": "portfolio",
        "n_sources": 5, "n_platforms": 2, "estimated_hours": 60, "available_hours": 120,
        "scores": {"demand_pain": 3.5, "competition": 3.5, "differentiation": 3.5,
                   "feasibility": 3.5, "risk": 3.5, "learning": 3.5},
        "split": split,
    }
    case.update(over)
    return case


def test_fast_tuning_path_matches_the_real_engine() -> None:
    """Every case in the labelled file, at several thresholds: same verdict as compute_verdict."""
    import dataclasses

    from eval.verdict.tune_and_eval import engine_verdicts, fast_verdicts
    from services.verdict.config_loader import load_verdict_config

    raw = Path("eval/verdict/labelled_ideas.json").read_text(encoding="utf-8")
    cases = json.loads(raw)["cases"]
    base = load_verdict_config()
    for t_go, t_no, floor in [(70, 50, 1.5), (73, 52, 1.7), (65, 45, 2.0)]:
        cfg = dataclasses.replace(base, t_go=t_go, t_no=t_no, floor=floor)
        assert fast_verdicts(cases, cfg) == engine_verdicts(cases, cfg)


def test_tuning_skips_unlabelled_and_reports_confusion() -> None:
    cases = [
        _base_case("a", "GO", scores={d: 4.5 for d in ["demand_pain", "competition",
                   "differentiation", "feasibility", "risk", "learning"]}),
        _base_case("b", "NO-GO", scores={d: 1.8 for d in ["demand_pain", "competition",
                   "differentiation", "feasibility", "risk", "learning"]}),
        _base_case("c", "INSUFFICIENT_EVIDENCE", n_sources=1, n_platforms=1),
        _base_case("d", ""),  # not labelled yet
    ]
    res = evaluate_labelled_set(cases, t_go=70.0, t_no=50.0, floor=1.5)
    assert res["total"] == 3
    assert res["agreement"] == 1.0
    assert res["go_on_nogo_errors"] == 0
    assert res["confusion_matrix"]["GO"] == {"GO": 1}


def test_threshold_search_and_inter_rater() -> None:
    from eval.verdict.tune_and_eval import inter_rater, search_thresholds
    from services.verdict.config_loader import load_verdict_config

    # Humans call ~72 a PIVOT and ~76 a GO: the search should raise T_go above 72
    low = {d: 3.6 for d in ["demand_pain", "competition", "differentiation",
                            "feasibility", "risk", "learning"]}
    high = {d: 3.8 for d in low}
    cases = [_base_case("p", "PIVOT", scores=low), _base_case("g", "GO", scores=high)]
    tuned = search_thresholds(cases, load_verdict_config())
    assert 72.0 < tuned.t_go <= 76.0

    rated = [
        {"idea_id": "x", "member_1_verdict": "GO", "member_2_verdict": "GO"},
        {"idea_id": "y", "member_1_verdict": "GO", "member_2_verdict": "PIVOT"},
        {"idea_id": "z", "member_1_verdict": "", "member_2_verdict": "GO"},
    ]
    ir = inter_rater(rated)
    assert ir["pairs"] == 2 and ir["raw_agreement"] == 0.5
    assert ir["disagreements"] == [{"idea_id": "y", "member_1": "GO", "member_2": "PIVOT"}]
