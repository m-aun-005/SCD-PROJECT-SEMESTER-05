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

    client = TestClient(agentops_app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/drift").status_code == 200
    assert client.get("/dashboard").status_code == 200
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "idea_validator_verdicts_total" in metrics.text

    reset_db_engine()
    get_settings.cache_clear()


def test_verdict_tuning_before_and_after_confusion_matrix() -> None:
    data = json.loads(Path("eval/verdict/labelled_ideas.json").read_text(encoding="utf-8"))
    cases = data["cases"]

    before = evaluate_labelled_set(cases, t_go=70.0, t_no=50.0, floor=1.5)
    after = evaluate_labelled_set(cases, t_go=73.0, t_no=52.0, floor=1.7)

    assert before["go_on_nogo_errors"] == 0
    assert after["go_on_nogo_errors"] == 0
    assert after["agreement"] >= before["agreement"]
    assert after["agreement"] >= 0.90
