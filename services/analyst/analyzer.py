from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from services.common.models import Card, Niche, NicheStat

_GAP_CUES: tuple[str, ...] = (
    "slow",
    "expensive",
    "missing",
    "manual",
    "broken",
    "hard to",
    "lack",
    "frustrating",
    "no support",
    "pain",
    "tedious",
    "complex",
)


@dataclass
class NicheGap:
    niche: str
    gap_summary: str
    evidence_ids: list[str]
    source_count: int


@dataclass
class NicheSummary:
    id: str
    name: str
    size: int
    trend_slope: float
    status: str
    monthly_series: list[dict[str, object]]


def _linear_slope(values: list[int]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = sum(values) / n
    num = sum((i - x_mean) * (y - y_mean) for i, y in enumerate(values))
    den = sum((i - x_mean) ** 2 for i in range(n))
    return round(num / den, 4) if den > 0 else 0.0


def analyze_niches(db: Session) -> dict[str, object]:
    """Recompute niche clusters, monthly time series, trend slopes, and status labels."""
    cards = list(
        db.scalars(select(Card).options(selectinload(Card.chunks))).all()
    )
    if not cards:
        return {"niches_updated": 0, "gaps_found": 0}

    by_niche: dict[str, list[Card]] = defaultdict(list)
    for card in cards:
        primary = (card.niche_tags[0] if card.niche_tags else "software").lower()
        by_niche[primary].append(card)

    updated = 0
    for niche_name, group in by_niche.items():
        niche = db.scalar(select(Niche).where(Niche.name == niche_name))
        if niche is None:
            niche = Niche(name=niche_name, size=len(group), trend_slope=0.0, status="flat")
            db.add(niche)
            db.flush()

        # Recompute monthly launches & mentions cleanly
        db.execute(delete(NicheStat).where(NicheStat.niche_id == niche.id))
        month_counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # [launches, mentions]
        for c in group:
            month_key = (
                c.published_at.strftime("%Y-%m")
                if c.published_at
                else c.fetched_at.strftime("%Y-%m")
            )
            if c.stage in {"launched", "open_source"}:
                month_counts[month_key][0] += 1
            month_counts[month_key][1] += 1

        sorted_months = sorted(month_counts.keys())
        totals = [month_counts[m][1] for m in sorted_months]
        slope = _linear_slope(totals)

        if slope > 0.25:
            status = "rising"
        elif len(group) >= 4 and slope <= 0.0:
            status = "saturated"
        else:
            status = "flat"

        niche.size = len(group)
        niche.trend_slope = slope
        niche.status = status

        for m in sorted_months:
            launches, mentions = month_counts[m]
            db.add(
                NicheStat(
                    niche_id=niche.id,
                    month=m,
                    launches=launches,
                    mentions=mentions,
                )
            )
        updated += 1

    db.commit()
    gaps = extract_gaps(db)
    return {"niches_updated": updated, "gaps_found": len(gaps)}


def list_niches(db: Session) -> list[NicheSummary]:
    niches = list(
        db.scalars(select(Niche).options(selectinload(Niche.stats)).order_by(Niche.size.desc())).all()
    )
    return [
        NicheSummary(
            id=n.id,
            name=n.name,
            size=n.size,
            trend_slope=n.trend_slope,
            status=n.status,
            monthly_series=[
                {"month": s.month, "launches": s.launches, "mentions": s.mentions}
                for s in sorted(n.stats, key=lambda x: x.month)
            ],
        )
        for n in niches
    ]


def extract_gaps(db: Session, *, niche_name: str | None = None) -> list[NicheGap]:
    """Identify recurring complaints/missing features citing actual evidence chunk IDs."""
    cards = list(db.scalars(select(Card).options(selectinload(Card.chunks))).all())
    grouped: dict[str, list[tuple[str, str, str]]] = defaultdict(list)

    for card in cards:
        primary = (card.niche_tags[0] if card.niche_tags else "software").lower()
        if niche_name and primary != niche_name.lower():
            continue
        text_lower = f"{card.problem} {card.text}".lower()
        matched_cues = [cue for cue in _GAP_CUES if cue in text_lower]
        if matched_cues and card.chunks:
            ev_id = card.chunks[0].id
            snippet = card.problem or card.summary
            grouped[primary].append((ev_id, matched_cues[0], snippet[:160]))

    gaps: list[NicheGap] = []
    for n_name, entries in grouped.items():
        ev_ids = [e[0] for e in entries[:5]]
        cues = sorted({e[1] for e in entries})
        sample_issue = entries[0][2]
        gaps.append(
            NicheGap(
                niche=n_name,
                gap_summary=(
                    f"Recurring complaints in {n_name} ({', '.join(cues)}): {sample_issue}"
                ),
                evidence_ids=ev_ids,
                source_count=len(entries),
            )
        )
    gaps.sort(key=lambda g: g.source_count, reverse=True)
    return gaps
