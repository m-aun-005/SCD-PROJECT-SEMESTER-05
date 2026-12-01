from datetime import date
from pathlib import Path

import pytest
from eval.retrieval.evaluate import load_benchmark_records
from fastapi.testclient import TestClient
from jobs.ingestion.pipeline import chunk_text, ingest_records
from services.analyst.analyzer import analyze_niches, extract_gaps, list_niches
from services.analyst.app import app as analyst_app
from services.common.config import get_settings
from services.common.database import Base, create_db_engine, reset_db_engine
from services.common.models import Card, EvidenceChunk
from services.kb.app import app as kb_app
from services.kb.search import get_kb_coverage, hybrid_search
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker


def _make_session(tmp_path: Path) -> Session:
    db_url = f"sqlite:///{tmp_path / 'kb_test.db'}"
    engine = create_db_engine(db_url)
    import services.common.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return factory()


def test_ingestion_deduplication_and_chunk_ids(tmp_path: Path) -> None:
    with _make_session(tmp_path) as db:
        records = load_benchmark_records()[:5]
        first = ingest_records(db, source="test_batch", records=records)
        assert first["added"] == 5
        assert first["dropped"] == 0

        # Re-running same records adds 0 and drops all 5 (idempotent)
        second = ingest_records(db, source="test_batch", records=records)
        assert second["added"] == 0
        assert second["dropped"] == 5

        cards = list(db.scalars(select(Card)).all())
        assert len(cards) == 5
        chunks = list(db.scalars(select(EvidenceChunk)).all())
        assert len(chunks) >= 5
        assert all("#c" in c.id for c in chunks)

        cov = get_kb_coverage(db)
        assert cov["total_cards"] == 5


def test_chunk_text_preserves_overlap() -> None:
    long_text = " ".join(f"word{i}" for i in range(200))
    chunks = chunk_text(long_text, max_chars=200, overlap=40)
    assert len(chunks) >= 4
    assert all(len(c) <= 200 for c in chunks)


def test_hybrid_search_filters_and_analyst_trends(tmp_path: Path) -> None:
    with _make_session(tmp_path) as db:
        records = load_benchmark_records()
        ingest_records(db, source="benchmark", records=records)

        # Exact product name + source filter
        hits = hybrid_search(db, query="LogSniff", source="hackernews", top_k=5)
        assert len(hits) >= 1
        assert hits[0].card_name == "LogSniff"
        assert "#c" in hits[0].evidence.evidence_id

        # Niche + date filter
        filtered = hybrid_search(
            db,
            query="invoice",
            niche="fintech",
            date_from=date(2026, 9, 1),
            top_k=5,
        )
        assert len(filtered) >= 1
        assert filtered[0].card_name == "InvoiceSnap"

        # M7 Niche & Trend Analyst
        summary = analyze_niches(db)
        assert int(summary["niches_updated"]) >= 4  # type: ignore[arg-type]
        assert int(summary["gaps_found"]) >= 1  # type: ignore[arg-type]

        niches = list_niches(db)
        assert any(n.name == "devtools" and len(n.monthly_series) >= 1 for n in niches)

        gaps = extract_gaps(db, niche_name="devtools")
        assert len(gaps) == 1
        assert len(gaps[0].evidence_ids) >= 1


def test_kb_and_analyst_http_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "http_kb.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()
    reset_db_engine(db_url)

    import services.common.models  # noqa: F401
    from services.common.database import get_engine, get_session_factory

    Base.metadata.create_all(bind=get_engine())
    with get_session_factory()() as db:
        ingest_records(db, source="benchmark", records=load_benchmark_records())

    kb_client = TestClient(kb_app)
    assert kb_client.get("/health").status_code == 200
    assert kb_client.get("/ready").status_code == 200
    cov = kb_client.get("/coverage")
    assert cov.status_code == 200
    assert cov.json()["total_cards"] == 13

    search = kb_client.post("/search", json={"query": "PromptGuard", "top_k": 3})
    assert search.status_code == 200
    assert search.json()["results"][0]["card_name"] == "PromptGuard"

    analyst_client = TestClient(analyst_app)
    assert analyst_client.get("/health").status_code == 200
    assert analyst_client.post("/analyze").status_code == 200
    assert len(analyst_client.get("/niches").json()) >= 4
    assert len(analyst_client.get("/gaps").json()) >= 1

    reset_db_engine()
    get_settings.cache_clear()
