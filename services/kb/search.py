import logging
import math
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from services.common.config import get_settings
from services.common.models import Card, EvidenceChunk
from services.common.schemas.knowledge import EvidenceItemSchema
from services.kb.embeddings import (
    QdrantSyncClient,
    chunk_vector_text,
    compute_embedding,
    cosine_similarity,
    tokenize,
)

logger = logging.getLogger(__name__)


@dataclass
class SearchHit:
    evidence: EvidenceItemSchema
    score: float
    bm25_score: float
    vector_score: float
    rerank_score: float
    card_name: str
    niche_tags: list[str]
    published_at: date | None
    card_summary: str = ""
    card_customer: str = ""
    vector_backend: str = "local"


_QDRANT_LIMIT = 1000


def _vector_scores(
    query_vector: list[float],
    filtered: list[tuple[EvidenceChunk, Card]],
    total_chunks: int,
) -> tuple[list[float], str]:
    """Cosine scores from Qdrant when it is enabled and complete, otherwise computed here."""
    settings = get_settings()
    if settings.qdrant_enabled:
        limit = min(len(filtered), _QDRANT_LIMIT)
        found = QdrantSyncClient(settings.qdrant_url).search(
            query_vector,
            limit=limit,
            evidence_ids=(
                [chunk.id for chunk, _ in filtered] if len(filtered) < total_chunks else None
            ),
        )
        # Fewer hits than asked means the collection is missing chunks: don't trust it
        known = {chunk.id for chunk, _ in filtered}
        if found is not None and len(known & found.keys()) >= limit:
            return [found.get(chunk.id, 0.0) for chunk, _ in filtered], "qdrant"
        logger.warning("Qdrant unavailable or incomplete; computing vector scores locally")
    return [
        cosine_similarity(
            query_vector, compute_embedding(chunk_vector_text(card.name, chunk.text))
        )
        for chunk, card in filtered
    ], "local"


def _bm25_scores(query_tokens: list[str], doc_tokens_list: list[list[str]]) -> list[float]:
    if not doc_tokens_list or not query_tokens:
        return [0.0] * len(doc_tokens_list)

    n_docs = len(doc_tokens_list)
    avg_dl = sum(len(d) for d in doc_tokens_list) / max(1, n_docs)
    df: Counter[str] = Counter()
    for doc_toks in doc_tokens_list:
        for t in set(doc_toks):
            df[t] += 1

    k1 = 1.5
    b = 0.75
    scores: list[float] = []
    for doc_toks in doc_tokens_list:
        tf = Counter(doc_toks)
        dl = len(doc_toks)
        score = 0.0
        for q in query_tokens:
            if q not in tf:
                continue
            idf = math.log(1.0 + (n_docs - df[q] + 0.5) / (df[q] + 0.5))
            freq = tf[q]
            denom = freq + k1 * (1.0 - b + b * (dl / max(1.0, avg_dl)))
            score += idf * ((freq * (k1 + 1.0)) / max(1e-9, denom))
        scores.append(score)
    return scores


def hybrid_search(
    db: Session,
    *,
    query: str,
    top_k: int = 10,
    source: str | None = None,
    niche: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[SearchHit]:
    """Hybrid search (BM25 + dense vector + RRF + feature reranking) with metadata filters."""
    stmt = select(EvidenceChunk).options(selectinload(EvidenceChunk.card))
    chunks = list(db.scalars(stmt).all())

    filtered: list[tuple[EvidenceChunk, Card]] = []
    for chunk in chunks:
        card = chunk.card
        if card is None:
            continue
        if source and card.source.lower() != source.lower():
            continue
        if niche and niche.lower() not in [t.lower() for t in (card.niche_tags or [])]:
            continue
        if date_from and card.published_at and card.published_at < date_from:
            continue
        if date_to and card.published_at and card.published_at > date_to:
            continue
        filtered.append((chunk, card))

    if not filtered:
        return []

    query_lower = query.strip().lower()
    query_tokens = tokenize(query)
    q_vec = compute_embedding(query)

    doc_tokens = [
        tokenize(f"{card.name} {' '.join(card.niche_tags or [])} {chunk.text}")
        for chunk, card in filtered
    ]
    bm25_list = _bm25_scores(query_tokens, doc_tokens)
    vec_list, backend = _vector_scores(q_vec, filtered, len(chunks))

    # Reciprocal Rank Fusion (RRF)
    bm25_order = sorted(range(len(filtered)), key=lambda i: bm25_list[i], reverse=True)
    vec_order = sorted(range(len(filtered)), key=lambda i: vec_list[i], reverse=True)
    bm25_rank = {idx: r + 1 for r, idx in enumerate(bm25_order)}
    vec_rank = {idx: r + 1 for r, idx in enumerate(vec_order)}

    rrf_k = 60.0
    now = datetime.now(UTC)
    hits: list[SearchHit] = []
    for i, (chunk, card) in enumerate(filtered):
        if bm25_list[i] <= 0.0 and vec_list[i] <= 0.05:
            continue
        rrf = (1.0 / (rrf_k + bm25_rank[i])) + (1.0 / (rrf_k + vec_rank[i]))

        # Reranker: exact phrase/name match + niche match + freshness boost
        combined_lower = f"{card.name} {chunk.text}".lower()
        phrase_boost = 0.03 if query_lower and query_lower in combined_lower else 0.0
        niche_boost = (
            0.015
            if any(t.lower() in query_tokens for t in (card.niche_tags or []))
            else 0.0
        )
        freshness_boost = 0.0
        if card.published_at is not None:
            age_days = max(0, (now.date() - card.published_at).days)
            freshness_boost = max(0.0, 0.01 * (1.0 - min(age_days, 365) / 365.0))

        final_score = round(rrf + phrase_boost + niche_boost + freshness_boost, 6)
        hits.append(
            SearchHit(
                evidence=EvidenceItemSchema(
                    evidence_id=chunk.id,
                    card_id=card.id,
                    quote=chunk.text,
                    source=card.source,
                    url=card.url,
                    retrieved_at=now,
                ),
                score=final_score,
                bm25_score=round(bm25_list[i], 4),
                vector_score=round(vec_list[i], 4),
                rerank_score=final_score,
                card_name=card.name,
                niche_tags=list(card.niche_tags or []),
                published_at=card.published_at,
                card_summary=card.summary or "",
                card_customer=card.customer or "",
                vector_backend=backend,
            )
        )

    hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:top_k]


def get_kb_coverage(db: Session) -> dict[str, object]:
    total_cards = db.scalar(select(func.count(Card.id))) or 0
    total_chunks = db.scalar(select(func.count(EvidenceChunk.id))) or 0
    rows = db.execute(select(Card.source, func.count(Card.id)).group_by(Card.source)).all()
    by_source = {str(src): int(cnt) for src, cnt in rows}
    newest = db.scalar(select(func.max(Card.published_at)))
    oldest = db.scalar(select(func.min(Card.published_at)))
    settings = get_settings()
    vector_points = (
        QdrantSyncClient(settings.qdrant_url).count() if settings.qdrant_enabled else None
    )

    return {
        "vector_store_points": vector_points,
        "total_cards": int(total_cards),
        "total_chunks": int(total_chunks),
        "sources": by_source,
        "newest_published_at": newest.isoformat() if newest else None,
        "oldest_published_at": oldest.isoformat() if oldest else None,
    }
