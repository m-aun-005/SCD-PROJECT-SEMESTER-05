import json
from datetime import date
from pathlib import Path

import yaml
from jobs.ingestion.pipeline import ingest_records
from services.kb.search import hybrid_search
from services.scouts.connectors import RawScoutRecord
from sqlalchemy.orm import Session


def load_benchmark_records(
    path: str | Path = "eval/retrieval/corpus_sample.json",
) -> list[RawScoutRecord]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    records: list[RawScoutRecord] = []
    for item in raw["cards"]:
        records.append(
            RawScoutRecord(
                name=item["name"],
                summary=item["summary"],
                problem=item["problem"],
                customer=item["customer"],
                niche_tags=item["niche_tags"],
                stage=item["stage"],
                source=item["source"],
                url=item["url"],
                published_at=date.fromisoformat(item["published_at"]),
                text=item["text"],
            )
        )
    return records


def evaluate_retrieval(
    db: Session,
    *,
    queries_path: str | Path = "eval/retrieval/queries.yaml",
    top_k: int = 5,
) -> dict[str, float]:
    cfg = yaml.safe_load(Path(queries_path).read_text(encoding="utf-8"))
    queries = cfg["queries"]

    hits_at_k = 0
    reciprocal_ranks: list[float] = []

    for q in queries:
        expected = {u.rstrip("/") for u in q["expected_urls"]}
        results = hybrid_search(db, query=q["query"], top_k=top_k)
        urls = [r.evidence.url.rstrip("/") for r in results]

        found_rank: int | None = None
        for idx, url in enumerate(urls, start=1):
            if url in expected:
                found_rank = idx
                break

        if found_rank is not None:
            hits_at_k += 1
            reciprocal_ranks.append(1.0 / found_rank)
        else:
            reciprocal_ranks.append(0.0)

    total = max(1, len(queries))
    return {
        "total_queries": float(len(queries)),
        "recall_at_5": round(hits_at_k / total, 4),
        "mrr": round(sum(reciprocal_ranks) / total, 4),
        "baseline_recall_at_5": float(cfg.get("baseline_recall_at_5", 0.75)),
    }


def seed_and_evaluate(db: Session) -> dict[str, float]:
    records = load_benchmark_records()
    ingest_records(db, source="benchmark_fixture", records=records)
    return evaluate_retrieval(db)
