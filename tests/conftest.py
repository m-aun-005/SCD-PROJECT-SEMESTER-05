from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from services.common.config import get_settings
from services.common.database import Base, get_engine, reset_db_engine
from services.gateway.app import create_app


@pytest.fixture()
def gateway_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[TestClient, None, None]:
    db_file = tmp_path / "test_gateway.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()
    reset_db_engine(db_url)

    import services.common.models  # noqa: F401

    engine = get_engine()
    Base.metadata.create_all(bind=engine)

    app = create_app()
    with TestClient(app) as client:
        yield client

    reset_db_engine()
    get_settings.cache_clear()
