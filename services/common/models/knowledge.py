from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from services.common.database import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


class Niche(Base):
    __tablename__ = "niches"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: _new_id("niche"))
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    trend_slope: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="flat")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    cards: Mapped[list["Card"]] = relationship(back_populates="niche")
    stats: Mapped[list["NicheStat"]] = relationship(
        back_populates="niche", cascade="all, delete-orphan"
    )


class Card(Base):
    __tablename__ = "cards"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: _new_id("card"))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    problem: Mapped[str] = mapped_column(Text, nullable=False, default="")
    customer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    niche_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("niches.id", ondelete="SET NULL"), nullable=True, index=True
    )
    niche_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    stage: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    funding_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    url: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    published_at: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    niche: Mapped["Niche | None"] = relationship(back_populates="cards")
    sources: Mapped[list["CardSource"]] = relationship(
        back_populates="card", cascade="all, delete-orphan"
    )
    chunks: Mapped[list["EvidenceChunk"]] = relationship(
        back_populates="card", cascade="all, delete-orphan"
    )


class CardSource(Base):
    __tablename__ = "card_sources"
    __table_args__ = (UniqueConstraint("card_id", "platform", "url", name="uq_card_source_url"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: _new_id("cs"))
    card_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cards.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    card: Mapped["Card"] = relationship(back_populates="sources")


class EvidenceChunk(Base):
    __tablename__ = "evidence_chunks"

    id: Mapped[str] = mapped_column(String(96), primary_key=True)  # e.g. card_8f21#c0
    card_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cards.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    published_at: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)

    card: Mapped["Card"] = relationship(back_populates="chunks")


class NicheStat(Base):
    __tablename__ = "niche_stats"
    __table_args__ = (UniqueConstraint("niche_id", "month", name="uq_niche_month"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: _new_id("ns"))
    niche_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("niches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    month: Mapped[str] = mapped_column(String(7), nullable=False, index=True)  # YYYY-MM
    launches: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mentions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    niche: Mapped["Niche"] = relationship(back_populates="stats")


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: _new_id("ing"))
    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    added: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dropped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
