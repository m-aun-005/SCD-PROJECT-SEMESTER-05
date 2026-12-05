"""Export / load a snapshot of the knowledge base (M6/M7) so the system does not depend on any
website being up (Guide §5: "Keep a snapshot of your card data").

The snapshot keeps the original ids (cards, chunks, niches), so evidence ids such as
``card_00a03d39#c0`` mean the same thing in every environment (laptop, Docker, Kubernetes) and in
the fine-tuning data.

    # export from the database DATABASE_URL points to (e.g. the laptop's SQLite file)
    python -m jobs.ingestion.snapshot_kb export --out jobs/ingestion/snapshot/kb_snapshot.jsonl.gz

    # load into the database DATABASE_URL points to (e.g. the cluster's Postgres); idempotent
    python -m jobs.ingestion.snapshot_kb load --file jobs/ingestion/snapshot/kb_snapshot.jsonl.gz
"""

import argparse
import gzip
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

from services.common.config import get_settings
from services.common.database import Base, get_session_factory
from services.common.models import Card, EvidenceChunk
from services.kb.embeddings import QdrantSyncClient, build_point
from sqlalchemy import Table, select
from sqlalchemy.orm import Session

# Parents before children so foreign keys are satisfied on load
TABLES = ("niches", "niche_stats", "cards", "card_sources", "evidence_chunks")
DEFAULT_FILE = "jobs/ingestion/snapshot/kb_snapshot.jsonl.gz"


def _table(name: str) -> Table:
    import services.common.models  # noqa: F401  (registers the tables)

    return Base.metadata.tables[name]


def _encode(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def _decode(table: Table, row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for col in table.columns:
        if col.name not in row:
            continue
        value = row[col.name]
        if isinstance(value, str) and value:
            ptype = getattr(col.type, "python_type", None)
            try:
                if ptype is datetime:
                    value = datetime.fromisoformat(value)
                elif ptype is date:
                    value = date.fromisoformat(value[:10])
            except (NotImplementedError, ValueError):
                pass
        out[col.name] = value
    return out


def export_snapshot(db: Session, path: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for name in TABLES:
            table = _table(name)
            rows = db.execute(select(table).order_by(table.c.id)).mappings().all()
            for row in rows:
                record = {k: _encode(v) for k, v in row.items()}
                fh.write(json.dumps({"table": name, "row": record}, ensure_ascii=False) + "\n")
            counts[name] = len(rows)
    return counts


def load_snapshot(db: Session, path: Path, batch_size: int = 500) -> dict[str, int]:
    """Insert rows whose id is not present yet; running it twice adds nothing."""
    by_table: dict[str, list[dict[str, Any]]] = {name: [] for name in TABLES}
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                item = json.loads(line)
                by_table[item["table"]].append(item["row"])

    added: dict[str, int] = {}
    for name in TABLES:
        table = _table(name)
        existing = set(db.scalars(select(table.c.id)).all())
        new_rows = [_decode(table, r) for r in by_table[name] if r["id"] not in existing]
        for start in range(0, len(new_rows), batch_size):
            db.execute(table.insert(), new_rows[start : start + batch_size])
        db.commit()
        added[name] = len(new_rows)
    return added


def sync_vector_store(db: Session) -> int | None:
    """Copy every chunk vector into Qdrant (idempotent). None when Qdrant refused or is down."""
    rows = db.execute(
        select(EvidenceChunk.id, EvidenceChunk.text, Card.id, Card.name, Card.source).join(
            Card, Card.id == EvidenceChunk.card_id
        )
    ).all()
    points = [
        build_point(
            evidence_id=ev_id, card_id=card_id, card_name=name, text=text, source=source
        )
        for ev_id, text, card_id, name, source in rows
    ]
    ok = QdrantSyncClient(get_settings().qdrant_url).upsert_points(points)
    return len(points) if ok else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export or load the knowledge-base snapshot.")
    parser.add_argument("action", choices=["export", "load", "sync"])
    parser.add_argument("--file", "--out", dest="file", default=DEFAULT_FILE)
    args = parser.parse_args(argv)

    with get_session_factory()() as db:
        if args.action == "sync":
            synced = sync_vector_store(db)
            if synced is None:
                print("Qdrant sync failed (is it running at QDRANT_URL?)")
                return 1
            print(f"Synced {synced} chunk vectors to Qdrant")
        elif args.action == "export":
            counts = export_snapshot(db, Path(args.file))
            print(f"Exported {counts} to {args.file}")
        else:
            added = load_snapshot(db, Path(args.file))
            print(f"Loaded {added} from {args.file} (rows already present were skipped)")
            if get_settings().qdrant_enabled:
                synced = sync_vector_store(db)
                print(
                    f"Synced {synced} chunk vectors to Qdrant"
                    if synced is not None
                    else "WARNING: Qdrant sync failed; search will compute vectors locally"
                )
    return 0


if __name__ == "__main__":
    sys.exit(main())
