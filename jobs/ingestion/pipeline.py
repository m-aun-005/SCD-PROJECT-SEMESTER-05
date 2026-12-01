import hashlib
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse, urlunparse
from uuid import uuid4

from services.common.config import get_settings
from services.common.models import Card, CardSource, EvidenceChunk, IngestionRun, Niche
from services.kb.embeddings import QdrantSyncClient, compute_embedding
from services.scouts.connectors import RawScoutRecord
from sqlalchemy import select
from sqlalchemy.orm import Session


def canonicalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    clean = parsed._replace(fragment="", netloc=parsed.netloc.lower())
    return urlunparse(clean).rstrip("/")


def compute_content_hash(name: str, text: str) -> str:
    norm = f"{name.strip().lower()}::{text.strip().lower()}"
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def chunk_text(text: str, *, max_chars: int = 360, overlap: int = 60) -> list[str]:
    """Split text deterministically into overlapping chunks for citation."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(len(cleaned), start + max_chars)
        if end < len(cleaned):
            split_at = cleaned.rfind(" ", start + max_chars // 2, end)
            if split_at > start:
                end = split_at
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(cleaned):
            break
        start = max(end - overlap, start + 1)
    return chunks


def _get_or_create_niche(db: Session, tag: str) -> Niche:
    norm_tag = tag.strip().lower() or "software"
    niche = db.scalar(select(Niche).where(Niche.name == norm_tag))
    if niche is None:
        niche = Niche(name=norm_tag, size=0, trend_slope=0.0, status="flat")
        db.add(niche)
        db.flush()
    return niche


def ingest_records(
    db: Session,
    *,
    source: str,
    records: list[RawScoutRecord],
    sync_qdrant: bool = False,
) -> dict[str, Any]:
    """Repeatable ingestion pipeline: dedupe by URL & hash, chunk with card IDs, index."""
    run = IngestionRun(source=source, status="running", added=0, dropped=0)
    db.add(run)
    db.flush()

    existing_urls = set(db.scalars(select(Card.url)).all())
    existing_hashes = set(db.scalars(select(Card.content_hash)).all())

    added = 0
    dropped = 0
    qdrant_points: list[dict[str, Any]] = []

    for rec in records:
        norm_url = canonicalize_url(rec.url)
        c_hash = compute_content_hash(rec.name, rec.text)
        if not norm_url or not rec.text.strip():
            dropped += 1
            continue
        if norm_url in existing_urls or c_hash in existing_hashes:
            dropped += 1
            continue

        existing_urls.add(norm_url)
        existing_hashes.add(c_hash)

        primary_tag = rec.niche_tags[0] if rec.niche_tags else "software"
        niche = _get_or_create_niche(db, primary_tag)
        niche.size += 1

        card_id = f"card_{uuid4().hex[:8]}"
        card = Card(
            id=card_id,
            name=rec.name,
            summary=rec.summary,
            problem=rec.problem,
            customer=rec.customer,
            niche_id=niche.id,
            niche_tags=rec.niche_tags,
            stage=rec.stage,
            funding_usd=rec.funding_usd,
            source=rec.source,
            url=norm_url,
            published_at=rec.published_at,
            fetched_at=datetime.now(UTC),
            text=rec.text,
            content_hash=c_hash,
        )
        db.add(card)
        db.flush()

        db.add(
            CardSource(
                card_id=card.id,
                platform=rec.source,
                url=norm_url,
                fetched_at=card.fetched_at,
            )
        )

        chunks = chunk_text(rec.text)
        for idx, chunk_str in enumerate(chunks):
            ev_id = f"{card.id}#c{idx}"
            db.add(
                EvidenceChunk(
                    id=ev_id,
                    card_id=card.id,
                    chunk_index=idx,
                    text=chunk_str,
                    published_at=rec.published_at,
                )
            )
            if sync_qdrant:
                qdrant_points.append(
                    {
                        "id": int.from_bytes(
                            hashlib.blake2b(ev_id.encode("utf-8"), digest_size=8).digest(),
                            "little",
                        ),
                        "vector": compute_embedding(chunk_str),
                        "payload": {
                            "evidence_id": ev_id,
                            "card_id": card.id,
                            "source": rec.source,
                            "niche_tags": rec.niche_tags,
                            "published_at": str(rec.published_at) if rec.published_at else None,
                        },
                    }
                )

        added += 1

    run.added = added
    run.dropped = dropped
    run.status = "completed"
    run.finished_at = datetime.now(UTC)
    db.commit()

    if sync_qdrant and qdrant_points:
        QdrantSyncClient(get_settings().qdrant_url).upsert_points(qdrant_points)

    return {"run_id": run.id, "source": source, "added": added, "dropped": dropped}
