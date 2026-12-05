from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from services.common.cache import reset_cache_client
from services.common.config import get_settings
from services.common.database import Base, get_engine, reset_db_engine
from services.gateway.app import create_app


@pytest.fixture(autouse=True)
def _hermetic_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[None, None, None]:
    """No test may use a real model key, http service mode, Redis, live scouting or traces/."""
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("SERVICE_MODE", "inprocess")
    monkeypatch.setenv("USE_SCORING_MODEL", "false")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setenv("TRACES_DIR", str(tmp_path / "traces"))
    # Never reach the internet; tests that need live scouting enable it with a fake transport
    monkeypatch.setenv("SCOUT_ON_DEMAND_ENABLED", "false")
    monkeypatch.setenv("QDRANT_ENABLED", "false")
    get_settings.cache_clear()
    reset_cache_client()
    yield
    get_settings.cache_clear()
    reset_cache_client()


@pytest.fixture()
def gateway_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
    db_file = tmp_path / "test_gateway.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    # Hermetic tests: never pick up a real key or service mode from a developer's .env
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("SERVICE_MODE", "inprocess")
    monkeypatch.setenv("USE_SCORING_MODEL", "false")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setenv("TRACES_DIR", str(tmp_path / "traces"))
    # Never reach the internet; tests that need live scouting enable it with a fake transport
    monkeypatch.setenv("SCOUT_ON_DEMAND_ENABLED", "false")
    monkeypatch.setenv("QDRANT_ENABLED", "false")
    get_settings.cache_clear()
    reset_cache_client()
    reset_db_engine(db_url)

    import services.common.models  # noqa: F401

    engine = get_engine()
    Base.metadata.create_all(bind=engine)

    app = create_app()
    with TestClient(app) as client:
        yield client

    reset_db_engine()
    get_settings.cache_clear()
    reset_cache_client()


@pytest.fixture()
def seeded_client(gateway_client: TestClient) -> Generator[TestClient, None, None]:
    """Gateway with the benchmark knowledge base loaded (13 chunks, 4 platforms)."""
    from eval.retrieval.evaluate import load_benchmark_records
    from jobs.ingestion.pipeline import ingest_records
    from services.common.database import get_session_factory

    with get_session_factory()() as db:
        ingest_records(db, source="benchmark", records=load_benchmark_records())
    yield gateway_client
    from services.orchestrator.executor import set_llm_factory

    set_llm_factory(None)
