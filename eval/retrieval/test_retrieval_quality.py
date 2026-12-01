from pathlib import Path

from services.common.database import Base, create_db_engine
from sqlalchemy.orm import sessionmaker

from eval.retrieval.evaluate import seed_and_evaluate


def test_retrieval_quality_gate_20_queries(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'retrieval_eval.db'}"
    engine = create_db_engine(db_url)
    import services.common.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    session_cls = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_cls() as db:
        metrics = seed_and_evaluate(db)

    assert metrics["total_queries"] >= 20
    assert metrics["recall_at_5"] >= metrics["baseline_recall_at_5"], (
        f"Retrieval Recall@5 ({metrics['recall_at_5']}) dropped below baseline "
        f"({metrics['baseline_recall_at_5']})"
    )
    assert metrics["mrr"] >= 0.70
    engine.dispose()
