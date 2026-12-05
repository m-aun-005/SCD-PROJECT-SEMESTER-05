"""Cached knowledge-base search (M2: "Redis for cached verdicts and retrieval").

The key holds the query, the filters and a stamp of the knowledge base, so new cards change the key
and a stale result is never served. Without Redis every call simply searches.
"""

from dataclasses import asdict
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.common.cache import build_retrieval_cache_key, get_cache_client
from services.common.config import get_settings
from services.common.models import Card, EvidenceChunk
from services.common.schemas.knowledge import EvidenceItemSchema
from services.kb.search import SearchHit, hybrid_search


def kb_stamp(db: Session) -> str:
    """Changes whenever cards or chunks are added or removed."""
    chunks = db.scalar(select(func.count(EvidenceChunk.id))) or 0
    cards, newest = db.execute(select(func.count(Card.id), func.max(Card.fetched_at))).one()
    return f"{cards}:{chunks}:{newest.isoformat() if newest else '-'}"


def _to_json(hit: SearchHit) -> dict[str, Any]:
    data = asdict(hit)
    data["evidence"] = hit.evidence.model_dump(mode="json")
    data["published_at"] = hit.published_at.isoformat() if hit.published_at else None
    return data


def _from_json(data: dict[str, Any]) -> SearchHit:
    published = data.get("published_at")
    return SearchHit(
        **{
            **data,
            "evidence": EvidenceItemSchema(**data["evidence"]),
            "published_at": date.fromisoformat(published) if published else None,
        }
    )


def cached_search(
    db: Session,
    *,
    query: str,
    top_k: int = 10,
    source: str | None = None,
    niche: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> tuple[list[SearchHit], bool]:
    """Return (hits, cache_hit)."""
    cache = get_cache_client()
    key = build_retrieval_cache_key(
        query=query.strip().lower(),
        top_k=top_k,
        source=source,
        niche=niche,
        date_from=date_from,
        date_to=date_to,
        kb=kb_stamp(db),
        database=get_settings().database_url,
    )
    payload, hit = cache.get_json(key)
    if hit and payload is not None:
        return [_from_json(item) for item in payload["hits"]], True
    hits = hybrid_search(
        db,
        query=query,
        top_k=top_k,
        source=source,
        niche=niche,
        date_from=date_from,
        date_to=date_to,
    )
    if hits:
        cache.set_json(key, {"hits": [_to_json(h) for h in hits]})
    return hits, False
