"""On-demand scouting for Validate step 2 (Project.pdf §3.2: "retrieve cards; scout on demand").

When the knowledge base has too few cards that match the idea, M3 asks the student to approve a
short live search. M4 scouts then query Hacker News and GitHub for the idea's keywords. All
fetches go through M5 and count against the run's page budget. M6i ingests the new records, and
Validate searches the knowledge base again. Each source can fail on its own: a failed source is
reported and the run carries on with whatever was found.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from services.common.clients import KBHit
from services.orchestrator.gates import _STOP, _TOKEN
from services.scouts.connectors import GitHubScout, HackerNewsScout, M5Transport, RawScoutRecord

logger = logging.getLogger(__name__)

_MAX_QUERY_TERMS = 3
_MIN_TERM_LEN = 3


def idea_terms(title: str) -> list[str]:
    """Distinctive words of the idea title, in order, without stop words or duplicates."""
    seen: dict[str, None] = {}
    for tok in _TOKEN.findall(title.lower()):
        tok = tok.strip(".-")
        if len(tok) >= _MIN_TERM_LEN and tok not in _STOP:
            seen.setdefault(tok, None)
    return list(seen)


def _matches(text: str, terms: list[str]) -> bool:
    """True when the text contains at least two of the idea terms (one if there is only one)."""
    lower = text.lower()
    return bool(terms) and sum(1 for t in terms if t in lower) >= min(2, len(terms))


def relevant_card_count(hits: list[KBHit], terms: list[str]) -> int:
    """Distinct cards among the hits whose name or text contains at least two idea terms."""
    return len(
        {
            h.evidence.card_id
            for h in hits
            if _matches(f"{h.card_name} {h.card_summary} {h.evidence.quote}", terms)
        }
    )


@dataclass
class ScoutReport:
    query: str
    pages: int = 0
    fetched: dict[str, int] = field(default_factory=dict)
    added: int = 0
    dropped: int = 0
    off_topic: int = 0
    errors: dict[str, str] = field(default_factory=dict)

    def summary(self) -> str:
        found = ", ".join(f"{src} {n}" for src, n in self.fetched.items()) or "nothing"
        text = (
            f"fetched {found}; added {self.added} new card(s), {self.dropped} duplicate(s), "
            f"{self.off_topic} off-topic"
        )
        if self.errors:
            text += "; failed: " + ", ".join(f"{s} ({e[:80]})" for s, e in self.errors.items())
        return text


Fetch = Callable[[str, int], list[RawScoutRecord]]


def _collect(
    name: str, terms: list[str], limit: int, fetch: Fetch, report: ScoutReport
) -> list[RawScoutRecord]:
    """Query with up to three terms; if that finds fewer than three records, retry with two."""
    queries = [terms[:_MAX_QUERY_TERMS]]
    if len(terms) > 2:
        queries.append(terms[:2])
    records: list[RawScoutRecord] = []
    for words in queries:
        report.pages += 1
        try:
            records = fetch(" ".join(words), limit)
        except Exception as exc:  # one failed source must not stop the run
            logger.warning("On-demand scout %s failed: %s", name, exc)
            report.errors[name] = str(exc)
            return []
        if len(records) >= 3:
            break
    report.fetched[name] = len(records)
    return records


def scout_on_demand(
    db: Session,
    *,
    terms: list[str],
    transport: M5Transport,
    limit: int = 10,
) -> ScoutReport:
    """Search Hacker News and GitHub for the idea terms and ingest what is new (M4 -> M5 -> M6i)."""
    from jobs.ingestion.pipeline import ingest_records

    report = ScoutReport(query=" ".join(terms[:_MAX_QUERY_TERMS]))
    hn = HackerNewsScout(transport)
    gh = GitHubScout(transport, token=os.getenv("GITHUB_TOKEN"))
    sources: dict[str, Fetch] = {
        "hackernews": lambda q, n: hn.collect(query=q, limit=n, by_date=False),
        "github": lambda q, n: gh.collect(query=f"{q} in:name,description", limit=n),
    }
    for name, fetch in sources.items():
        fetched = _collect(name, terms, limit, fetch, report)
        # Search engines also return loose matches; keep them out of the knowledge base
        records = [r for r in fetched if _matches(f"{r.name} {r.text}", terms)]
        report.off_topic += len(fetched) - len(records)
        if records:
            stats = ingest_records(db, source=name, records=records)
            report.added += int(stats["added"])
            report.dropped += int(stats["dropped"])
    return report
