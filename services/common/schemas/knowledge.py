from datetime import date, datetime

from pydantic import BaseModel, Field


class IdeaCardSchema(BaseModel):
    id: str
    name: str
    summary: str
    problem: str = ""
    customer: str = ""
    niche_tags: list[str] = Field(default_factory=list)
    stage: str = "unknown"
    funding_usd: float | None = None
    source: str
    url: str
    published_at: date | None = None
    fetched_at: datetime
    text: str


class EvidenceItemSchema(BaseModel):
    evidence_id: str
    card_id: str
    quote: str
    source: str
    url: str
    retrieved_at: datetime
