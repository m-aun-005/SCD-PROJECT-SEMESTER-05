import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from eval.retrieval.evaluate import load_benchmark_records
from fastapi.testclient import TestClient
from jobs.finetune.build_dataset import build_dataset_from_db, split_by_idea
from jobs.finetune.evaluate_models import (
    compute_metrics_for_predictions,
    format_comparison_markdown,
)
from jobs.finetune.evaluate_models import main as evaluate_main
from jobs.ingestion.pipeline import ingest_records
from services.common.database import Base, create_db_engine
from services.common.llm.client import ReplayLLMClient
from services.common.schemas.knowledge import EvidenceItemSchema
from services.common.schemas.verdict import DimensionName
from services.scorer.app import app as scorer_app
from services.scorer.service import ScoreRequest, score_with_fallback
from sqlalchemy.orm import sessionmaker


def test_build_dataset_and_split_by_idea_no_leakage(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'ft_test.db'}"
    engine = create_db_engine(db_url)
    import services.common.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with factory() as db:
        ingest_records(db, source="benchmark", records=load_benchmark_records())
        examples = build_dataset_from_db(db, target_examples=13)

    assert len(examples) == 13
    dims_seen = {ex["dimension"] for ex in examples}
    assert len(dims_seen) == 6  # all 6 dimensions covered

    train, test = split_by_idea(examples, train_ratio=0.8)
    assert len(train) > 0 and len(test) > 0
    train_ideas = {ex["idea_id"] for ex in train}
    test_ideas = {ex["idea_id"] for ex in test}
    assert train_ideas.isdisjoint(test_ideas)

    # Verify exact Guide §6.1 message format
    sample = examples[0]
    assert len(sample["messages"]) == 3
    assert sample["messages"][0]["role"] == "system"
    assert sample["messages"][1]["role"] == "user"
    assert sample["messages"][2]["role"] == "assistant"
    parsed = json.loads(sample["messages"][2]["content"])
    assert {"score", "confidence", "evidence_ids", "reason"} <= set(parsed.keys())
    engine.dispose()


def test_evaluate_models_metrics_calculation() -> None:
    rows = [
        {
            "messages": [
                {"role": "system", "content": "Score demand_pain"},
                {"role": "user", "content": "IDEA: A\nEVIDENCE: [card_1#c0] slow"},
                {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "score": 4.0,
                            "confidence": 0.8,
                            "evidence_ids": ["card_1#c0"],
                            "reason": "ok",
                        }
                    ),
                },
            ]
        },
        {
            "messages": [
                {"role": "system", "content": "Score demand_pain"},
                {"role": "user", "content": "IDEA: B\nEVIDENCE: [card_2#c0] weak"},
                {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "score": 1.0,
                            "confidence": 0.7,
                            "evidence_ids": ["card_2#c0"],
                            "reason": "ok",
                        }
                    ),
                },
            ]
        },
    ]
    raw_outputs = [
        json.dumps(
            {
                "score": 3.5,
                "confidence": 0.8,
                "evidence_ids": ["card_1#c0"],
                "reason": "good",
            }
        ),
        "not json",
    ]
    metrics = compute_metrics_for_predictions(
        model_name="ft-qwen",
        rows=rows,
        raw_outputs=raw_outputs,
        latencies_ms=[120.0, 140.0],
        costs_usd=[0.0, 0.0],
    )
    assert metrics.examples == 2
    assert metrics.mae == 0.5
    assert metrics.within_1_point_rate == 0.5
    assert metrics.valid_json_rate == 0.5
    assert metrics.real_evidence_id_rate == 0.5
    md = format_comparison_markdown([metrics])
    assert "ft-qwen" in md


def test_evaluate_models_stops_when_model_server_is_down(tmp_path: Path) -> None:
    """A server that is down must not be scored as invalid model output."""
    row = {
        "messages": [
            {"role": "system", "content": "Score demand_pain"},
            {"role": "user", "content": "IDEA: A"},
            {"role": "assistant", "content": json.dumps({"score": 3.0, "evidence_ids": []})},
        ]
    }
    test_file = tmp_path / "test.jsonl"
    test_file.write_text(json.dumps(row) + "\n", encoding="utf-8")
    code = evaluate_main(
        [
            "--test-file", str(test_file),
            "--out-dir", str(tmp_path / "out"),
            "--finetuned-url", "http://127.0.0.1:9/v1",
            "--skip-hosted",
        ]
    )
    assert code == 2
    assert not (tmp_path / "out" / "comparison.json").exists()
    assert not (tmp_path / "out" / "partial_fine_tuned.json").exists()


def test_m10_scorer_retries_and_falls_back_to_hosted() -> None:
    ev = [
        EvidenceItemSchema(
            evidence_id="card_1#c0",
            card_id="card_1",
            quote="CI triage is slow.",
            source="hackernews",
            url="https://news.ycombinator.com/item?id=1",
            retrieved_at=datetime.now(UTC),
        )
    ]
    req = ScoreRequest(
        dimension=DimensionName.DEMAND_PAIN,
        rubric_version="demand_pain@v1",
        idea="LogSniff",
        evidence=ev,
    )

    # Case 1: local model returns invalid JSON twice -> falls back to hosted
    local_bad = ReplayLLMClient(["bad json", "still bad json"])
    hosted_ok = ReplayLLMClient(
        [
            json.dumps(
                {
                    "score": 4.0,
                    "confidence": 0.85,
                    "evidence_ids": ["card_1#c0"],
                    "reason": "Hosted fallback score",
                }
            )
        ]
    )
    res_fallback = score_with_fallback(req, local_llm=local_bad, hosted_llm=hosted_ok)
    assert res_fallback.fallback_used is True
    assert res_fallback.score == 4.0

    # Case 2: local model succeeds on retry
    local_retry = ReplayLLMClient(
        [
            "bad json",
            json.dumps(
                {
                    "score": 3.5,
                    "confidence": 0.8,
                    "evidence_ids": ["card_1#c0"],
                    "reason": "Local LoRA score",
                }
            ),
        ]
    )
    res_local = score_with_fallback(req, local_llm=local_retry, hosted_llm=hosted_ok)
    assert res_local.fallback_used is False
    assert res_local.score == 3.5


def test_m10_scorer_http_health_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(scorer_app)
    assert client.get("/health").status_code == 200
    # No local model and no hosted key: the scorer cannot score, so it must not be ready
    monkeypatch.delenv("M10_MODEL_URL", raising=False)
    assert client.get("/ready").status_code == 503
    # A configured local model (M10) makes it ready
    monkeypatch.setenv("M10_MODEL_URL", "http://model-server:8010/v1")
    assert client.get("/ready").status_code == 200
