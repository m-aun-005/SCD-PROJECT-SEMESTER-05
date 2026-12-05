"""Validate step 2, "scout on demand" (Project.pdf §3.2, M4 via M5): offline with a fake M5."""

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from services.common.clients import KBHit, ServiceClients
from services.common.config import get_settings
from services.common.database import Base, create_db_engine, get_session_factory
from services.common.exceptions import ExternalServiceError
from services.common.models import Card
from services.common.schemas.knowledge import EvidenceItemSchema
from services.orchestrator.scouting import idea_terms, relevant_card_count, scout_on_demand
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from tests.test_runs_end_to_end import _all_evidence_ids, _install_llm, _login

IDEA = {
    "title": "Quantum knitting pattern generator",
    "description": "Generates knitting patterns from photos for hobby knitters.",
    "target_user": "hobby knitters",
    "estimated_hours": 60,
}


class FakeM5:
    """Answers like the HN Algolia and GitHub search APIs; records every URL it was asked for."""

    def __init__(self, *, hn_hits: int = 3, github_fails: bool = False) -> None:
        self.hn_hits = hn_hits
        self.github_fails = github_fails
        self.urls: list[str] = []
        self.run_ids: list[str] = []
        self.extra_repos: list[dict[str, Any]] = []

    def fetch_json(self, url: str, **_: Any) -> Any:
        self.urls.append(url)
        if "api.github.com" in url:
            if self.github_fails:
                raise ExternalServiceError("M5 HTTP error 429: rate limited")
            return {
                "items": self.extra_repos
                + [
                    {
                        "full_name": "knit/quantum-knit",
                        "description": "Quantum knitting pattern generator from photos",
                        "html_url": "https://github.com/knit/quantum-knit",
                        "topics": ["knitting"],
                        "created_at": "2026-10-01T00:00:00Z",
                        "language": "Python",
                        "stargazers_count": 40,
                    }
                ]
            }
        return {
            "hits": [
                {
                    "title": f"Show HN: Knitting pattern generator {i} for quantum hobbyists",
                    "story_text": "Turns a photo into a knitting pattern; knitters asked for it.",
                    "objectID": str(9000 + i),
                    "url": f"https://knit.example.com/{i}",
                    "created_at": "2026-11-01T00:00:00Z",
                }
                for i in range(self.hn_hits)
            ]
        }


def _hit(card_id: str, text: str) -> KBHit:
    return KBHit(
        evidence=EvidenceItemSchema(
            evidence_id=f"{card_id}#c0",
            card_id=card_id,
            quote=text,
            source="hackernews",
            url=f"https://example.com/{card_id}",
            retrieved_at=datetime.now(UTC),
        ),
        score=0.1,
        card_name=card_id,
        niche_tags=[],
    )


def test_idea_terms_and_matching_cards() -> None:
    terms = idea_terms("Review dashboard for pull requests written by AI coding agents")
    assert terms[:3] == ["review", "dashboard", "pull"]
    hits = [
        _hit("card_a", "A review dashboard for teams"),
        _hit("card_b", "Pull request review bot"),
        _hit("card_c", "Weather app"),
        _hit("card_a", "A second chunk of the same card: review dashboard"),
    ]
    assert relevant_card_count(hits, terms) == 2  # card_a once, card_b; card_c does not match


def test_scout_on_demand_ingests_and_survives_a_failed_source() -> None:
    engine = create_db_engine("sqlite:///:memory:")
    import services.common.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    m5 = FakeM5(hn_hits=2, github_fails=True)
    with sessionmaker(bind=engine)() as db:
        report = scout_on_demand(db, terms=idea_terms(IDEA["title"]), transport=m5, limit=10)
        cards = db.scalars(select(Card)).all()

    # HN found only 2 records for three terms, so it retried with two; GitHub failed once
    assert [u.split("?")[0] for u in m5.urls] == [
        "https://hn.algolia.com/api/v1/search",
        "https://hn.algolia.com/api/v1/search",
        "https://api.github.com/search/repositories",
    ]
    assert "query=quantum+knitting+pattern" in m5.urls[0]
    assert "query=quantum+knitting&" in m5.urls[1]
    assert report.pages == 3
    assert report.added == 2 and len(cards) == 2
    assert "github" in report.errors and report.fetched == {"hackernews": 2}
    assert "failed: github" in report.summary()
    engine.dispose()


def test_off_topic_search_results_are_not_ingested() -> None:
    engine = create_db_engine("sqlite:///:memory:")
    import services.common.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    m5 = FakeM5()
    m5.extra_repos = [
        {
            "full_name": "someone/weather-cli",
            "description": "Terminal weather forecasts",
            "html_url": "https://github.com/someone/weather-cli",
            "created_at": "2026-10-01T00:00:00Z",
        }
    ]
    with sessionmaker(bind=engine)() as db:
        report = scout_on_demand(db, terms=idea_terms(IDEA["title"]), transport=m5)
        urls = set(db.scalars(select(Card.url)).all())
    assert report.fetched == {"hackernews": 3, "github": 2}
    assert report.off_topic == 1 and report.added == 4
    assert "https://github.com/someone/weather-cli" not in urls
    engine.dispose()


def _enable_scouting(monkeypatch: pytest.MonkeyPatch, m5: FakeM5) -> None:
    monkeypatch.setenv("SCOUT_ON_DEMAND_ENABLED", "true")
    get_settings.cache_clear()

    def transport(self: ServiceClients, run_id: str) -> FakeM5:
        m5.run_ids.append(run_id)
        return m5

    monkeypatch.setattr(ServiceClients, "scout_transport", transport)


def _messages(client: TestClient, run_id: str, headers: dict[str, str]) -> str:
    with client.stream("GET", f"/runs/{run_id}/events", headers=headers) as resp:
        return "".join(resp.iter_text())


def test_validate_asks_before_scouting_then_ingests_and_searches_again(
    seeded_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_llm(_all_evidence_ids(), skeptic_objects=False)
    m5 = FakeM5()
    _enable_scouting(monkeypatch, m5)
    headers = _login(seeded_client, "scout@nu.edu.pk")

    run_id = seeded_client.post("/validate", headers=headers, json=IDEA).json()["run_id"]
    paused = seeded_client.get(f"/runs/{run_id}", headers=headers).json()
    assert paused["status"] == "awaiting_approval"
    assert paused["pending_approval_action"] == "scout_on_demand"
    assert paused["pending_approval_cost_usd"] == 0.0
    assert m5.urls == []  # nothing is fetched before the student approves

    seeded_client.post(f"/runs/{run_id}/approve", headers=headers, json={"decision": "approve"})
    done = seeded_client.get(f"/runs/{run_id}", headers=headers).json()
    assert done["status"] == "completed", done
    assert done["verdict"] is not None
    assert m5.run_ids == [run_id]  # M5 charges the fetched pages to this run

    with get_session_factory()() as db:
        new_cards = db.scalars(select(Card).where(Card.url.like("%knit%"))).all()
    assert len(new_cards) == 4  # 3 Hacker News stories + 1 GitHub repository
    events = _messages(seeded_client, run_id, headers)
    assert "Live scouting for 'quantum knitting pattern'" in events
    assert "added 4 new card(s)" in events


def test_declining_scouting_continues_with_the_current_evidence(
    seeded_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_llm(_all_evidence_ids(), skeptic_objects=False)
    m5 = FakeM5()
    _enable_scouting(monkeypatch, m5)
    headers = _login(seeded_client, "noscout@nu.edu.pk")

    run_id = seeded_client.post("/validate", headers=headers, json=IDEA).json()["run_id"]
    seeded_client.post(f"/runs/{run_id}/approve", headers=headers, json={"decision": "decline"})
    done = seeded_client.get(f"/runs/{run_id}", headers=headers).json()
    assert done["status"] == "completed", done  # other declined approvals stop the run
    assert done["verdict"] is not None
    assert m5.urls == []
    assert "Live scouting declined" in _messages(seeded_client, run_id, headers)


def test_idea_with_enough_matching_cards_does_not_scout(
    seeded_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_llm(_all_evidence_ids(), skeptic_objects=False)
    m5 = FakeM5()
    _enable_scouting(monkeypatch, m5)
    # The 13-chunk test corpus has one matching card (LogSniff) for this idea
    monkeypatch.setenv("SCOUT_ON_DEMAND_MIN_CARDS", "1")
    get_settings.cache_clear()
    headers = _login(seeded_client, "covered@nu.edu.pk")
    body = {
        "title": "CI log triage for GitHub Actions",
        "description": "Triage failing GitHub Actions logs locally.",
        "target_user": "students",
        "estimated_hours": 50,
    }
    run_id = seeded_client.post("/validate", headers=headers, json=body).json()["run_id"]
    done = seeded_client.get(f"/runs/{run_id}", headers=headers).json()
    assert done["status"] == "completed", done
    assert m5.urls == []
