"""End-to-end runs through the gateway with recorded (scripted) model responses.

Covers U2 Discover, U3 live events, U4 approval, U5 clarifying questions, U7 what-if re-score,
U8 challenge, the Risk and Duplicate gates found by the orchestrator, rate limits, and the
http service mode (every module called over its own API).
"""

import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from services.common.config import get_settings
from services.common.database import get_session_factory
from services.common.llm.client import ScriptedLLMClient
from services.common.models import EvidenceChunk
from services.orchestrator.executor import set_llm_factory
from sqlalchemy import select


def _all_evidence_ids() -> list[str]:
    with get_session_factory()() as db:
        return list(db.scalars(select(EvidenceChunk.id)).all())


def _scores_json(
    ids: list[str], *, risk_blocker: str | None = None, differentiation: float = 4.0
) -> str:
    def entry(score: float, conf: float, ev: list[str], reason: str) -> dict[str, Any]:
        return {"score": score, "confidence": conf, "evidence_ids": ev, "reason": reason}

    scores = {
        "demand_pain": entry(4.0, 0.8, ids, "Recurring pain across sources"),
        "competition": entry(3.5, 0.8, ids, "Few direct competitors"),
        "differentiation": entry(differentiation, 0.8, ids, "Gap assessment"),
        "feasibility": entry(4.5, 0.9, ["profile#hours"], "Fits available hours"),
        "risk": entry(1.0 if risk_blocker else 4.5, 0.8, ids, "Risk assessment"),
        "learning": entry(4.0, 0.9, ["profile#goal"], "Strong portfolio value"),
    }
    if risk_blocker:
        scores["risk"]["blocker"] = risk_blocker
    return json.dumps({"scores": scores})


def _install_llm(
    ids: list[str],
    *,
    risk_blocker: str | None = None,
    skeptic_objects: bool = True,
    differentiation: float = 4.0,
) -> Callable[[], ScriptedLLMClient]:
    ideas = json.dumps(
        {
            "ideas": [
                {
                    "title": "FlakeHound",
                    "description": "Detects flaky CI tests offline from local logs.",
                    "target_user": "university students learning CI",
                    "niche": "devtools",
                    "estimated_hours": 60,
                    "gap_evidence_ids": ids,
                },
                {
                    "title": "QuizForge",
                    "description": "Turns lecture notes into practice quizzes.",
                    "target_user": "first-year students",
                    "niche": "edtech",
                    "estimated_hours": 50,
                    "gap_evidence_ids": ids,
                },
            ]
        }
    )
    skeptic_validate = json.dumps(
        {
            "objections": (
                [
                    {
                        "idea_title": "x",
                        "dimension": "competition",
                        "claim": "Similar tools exist",
                        "evidence_ids": ids,
                        "fatal": False,
                    },
                    {
                        "idea_title": "x",
                        "dimension": "demand_pain",
                        "claim": "Unsupported guess",
                        "evidence_ids": ["card_fake#c0"],
                        "fatal": False,
                    },
                ]
                if skeptic_objects
                else []
            )
        }
    )

    def factory() -> ScriptedLLMClient:
        return ScriptedLLMClient(
            {
                "Ideator": ideas,
                "Skeptic": skeptic_validate,
                "rubric scorer": _scores_json(
                    ids, risk_blocker=risk_blocker, differentiation=differentiation
                ),
            }
        )

    set_llm_factory(factory)
    return factory


def _login(client: TestClient, email: str) -> dict[str, str]:
    client.post("/auth/register", json={"email": email, "password": "strongpassword123"})
    tok = client.post("/auth/login", json={"email": email, "password": "strongpassword123"})
    return {"Authorization": f"Bearer {tok.json()['access_token']}"}


def test_validate_with_agents_clarify_challenge_and_live_events(seeded_client: TestClient) -> None:
    ids = _all_evidence_ids()
    _install_llm(ids)
    headers = _login(seeded_client, "agents@nu.edu.pk")

    created = seeded_client.post(
        "/validate",
        headers=headers,
        json={
            "title": "Offline flaky test detector",
            "description": "Finds flaky CI tests from local GitHub Actions logs without uploads.",
            "target_user": "university students learning CI",
        },
    )
    assert created.status_code == 202
    run_id = created.json()["run_id"]

    # U5: the only missing fact that changes the verdict is the build effort
    paused = seeded_client.get(f"/runs/{run_id}", headers=headers).json()
    assert paused["status"] == "awaiting_answer"
    assert paused["pending_question_key"] == "estimated_hours"

    done = seeded_client.post(f"/runs/{run_id}/answer", headers=headers, json={"answer": "60h"})
    assert done.status_code == 200
    status = seeded_client.get(f"/runs/{run_id}", headers=headers).json()
    assert status["status"] == "completed", status
    verdict = status["verdict"]
    assert verdict["verdict"] == "GO"
    assert verdict["gates"]["evidence"] == "pass"
    assert verdict["versions"]["prompts"].startswith("p2(")
    # Challenge step: the critic accepted the evidence-backed objection (-0.5 on competition)
    comp = next(s for s in verdict["scores"] if s["dimension"] == "competition")
    assert comp["score"] == 3.0
    # Every non-profile evidence id cited on the card exists in the knowledge base
    for s in verdict["scores"]:
        for eid in s["evidence_ids"]:
            assert eid.startswith("profile#") or eid in ids

    # U3: live events show agents, tool calls and spend; the stream ends with a status event
    stream = seeded_client.get(f"/runs/{run_id}/events", headers=headers)
    assert stream.status_code == 200
    steps = [
        json.loads(line[len("data: ") :])
        for line in stream.text.splitlines()
        if line.startswith("data: ") and '"step_id"' in line
    ]
    agents = {e["agent"] for e in steps}
    assert {"kb_retriever", "demand_pain_scorer", "skeptic", "critic", "verdict_engine"} <= agents
    assert any("Reused" in e["message"] for e in steps)  # resumed run reused evidence
    assert steps[-1]["cost_usd"] > 0
    assert "event: status" in stream.text and '"status": "completed"' in stream.text


def test_duplicate_gate_asks_for_target_user_and_answer_decides(seeded_client: TestClient) -> None:
    ids = _all_evidence_ids()
    # Duplicate gate only fails when Differentiation < 3 (Project.pdf §5.2)
    _install_llm(ids, skeptic_objects=False, differentiation=2.0)
    headers = _login(seeded_client, "dup@nu.edu.pk")
    body = {
        "title": "LogSniff",
        "description": "Fast local CI log triage for failing GitHub Actions runs.",
        "estimated_hours": 40,
    }

    same_user = seeded_client.post("/validate", headers=headers, json=body).json()["run_id"]
    q = seeded_client.get(f"/runs/{same_user}", headers=headers).json()
    assert q["pending_question_key"] == "target_user"
    assert "LogSniff" in q["pending_question"]
    seeded_client.post(f"/runs/{same_user}/answer", headers=headers, json={"answer": "developers"})
    res = seeded_client.get(f"/runs/{same_user}", headers=headers).json()
    assert res["verdict"]["verdict"] == "NO-GO"
    assert res["verdict"]["gates"]["duplicate"] == "fail"
    assert "LogSniff" in res["verdict"]["summary_reason"]

    other_user = seeded_client.post("/validate", headers=headers, json=body).json()["run_id"]
    seeded_client.post(
        f"/runs/{other_user}/answer",
        headers=headers,
        json={"answer": "university teaching assistants grading labs"},
    )
    res2 = seeded_client.get(f"/runs/{other_user}", headers=headers).json()
    assert res2["verdict"]["gates"]["duplicate"] == "pass"


def test_risk_gate_from_rail_and_from_evidence_backed_scorer(seeded_client: TestClient) -> None:
    ids = _all_evidence_ids()
    headers = _login(seeded_client, "risk@nu.edu.pk")

    _install_llm(ids, skeptic_objects=False)
    rail = seeded_client.post(
        "/validate",
        headers=headers,
        json={
            "title": "Paywall skipper",
            "description": "A browser extension to bypass the paywall of news sites.",
            "target_user": "students",
            "estimated_hours": 30,
        },
    ).json()["run_id"]
    v = seeded_client.get(f"/runs/{rail}", headers=headers).json()["verdict"]
    assert v["verdict"] == "NO-GO"
    assert v["gates"]["risk"] == "fail"

    _install_llm(ids, risk_blocker="Platform terms forbid automated access", skeptic_objects=False)
    scorer = seeded_client.post(
        "/validate",
        headers=headers,
        json={
            "title": "Campus marketplace bot",
            "description": "Automates posting listings to a campus marketplace group.",
            "target_user": "students selling books",
            "estimated_hours": 30,
        },
    ).json()["run_id"]
    v2 = seeded_client.get(f"/runs/{scorer}", headers=headers).json()["verdict"]
    assert v2["gates"]["risk"] == "fail"
    assert "Platform terms" in v2["summary_reason"]


def test_discover_returns_ranked_ideas_with_verdicts(seeded_client: TestClient) -> None:
    ids = _all_evidence_ids()
    _install_llm(ids)
    headers = _login(seeded_client, "discover@nu.edu.pk")

    run_id = seeded_client.post(
        "/discover", headers=headers, json={"niche": "devtools", "max_ideas": 2}
    ).json()["run_id"]
    status = seeded_client.get(f"/runs/{run_id}", headers=headers).json()
    assert status["status"] == "completed", status
    results = status["results"]
    assert [r["rank"] for r in results] == list(range(1, len(results) + 1))
    assert len(results) == 2
    assert results[0]["score"] >= results[1]["score"]
    assert all(r["verdict"] in {"GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"} for r in results)

    ideas = seeded_client.get("/ideas", headers=headers).json()
    assert {i["source"] for i in ideas} == {"generated"}
    versions = seeded_client.get(f"/ideas/{results[0]['idea_id']}/versions", headers=headers)
    assert versions.json()[0]["verdict"] is not None


def test_budget_pause_then_approve_or_decline(
    seeded_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _all_evidence_ids()
    _install_llm(ids, skeptic_objects=False)
    monkeypatch.setenv("DEFAULT_RUN_BUDGET_USD", "0.001")
    get_settings.cache_clear()
    headers = _login(seeded_client, "budget@nu.edu.pk")
    body = {
        "title": "Offline flaky test detector",
        "description": "Finds flaky CI tests from local GitHub Actions logs.",
        "target_user": "students",
        "estimated_hours": 50,
    }

    run_id = seeded_client.post("/validate", headers=headers, json=body).json()["run_id"]
    paused = seeded_client.get(f"/runs/{run_id}", headers=headers).json()
    assert paused["status"] == "awaiting_approval"
    assert paused["pending_approval_action"] == "parallel_validation_scorers"
    assert paused["pending_approval_cost_usd"] > 0

    seeded_client.post(f"/runs/{run_id}/approve", headers=headers, json={"decision": "approve"})
    resumed = seeded_client.get(f"/runs/{run_id}", headers=headers).json()
    assert resumed["status"] == "completed", resumed
    assert resumed["verdict"] is not None

    run2 = seeded_client.post("/validate", headers=headers, json=body).json()["run_id"]
    seeded_client.post(f"/runs/{run2}/approve", headers=headers, json={"decision": "decline"})
    stopped = seeded_client.get(f"/runs/{run2}", headers=headers).json()
    assert stopped["status"] == "stopped"
    assert stopped["verdict"] is None


def test_challenge_defends_real_claim_and_whatif_rescores(seeded_client: TestClient) -> None:
    ids = _all_evidence_ids()
    _install_llm(ids, skeptic_objects=False)
    headers = _login(seeded_client, "whatif@nu.edu.pk")
    created = seeded_client.post(
        "/validate",
        headers=headers,
        json={
            "title": "Offline flaky test detector",
            "description": "Finds flaky CI tests from local GitHub Actions logs.",
            "target_user": "students",
            "estimated_hours": 60,
        },
    ).json()
    idea_id = created["idea_id"]

    defended = seeded_client.post(
        f"/ideas/{idea_id}/challenge", headers=headers, json={"claim_dimension": "demand_pain"}
    ).json()
    assert defended["checks"][0]["action"] == "defended"
    assert defended["new_version_created"] is False

    objection = seeded_client.post(
        f"/ideas/{idea_id}/challenge",
        headers=headers,
        json={
            "objections": [
                {"dimension": "competition", "claim": "Crowded", "evidence_ids": ids[:1]},
                {"dimension": "risk", "claim": "Made up", "evidence_ids": ["card_nope#c0"]},
            ]
        },
    ).json()
    assert [c["action"] for c in objection["checks"]] == ["accepted", "discarded"]
    assert objection["verdict"]["version"] == 2

    whatif = seeded_client.post(
        f"/ideas/{idea_id}/whatif",
        headers=headers,
        json={"dimension": "competition", "delta": 1.0, "apply": True},
    )
    assert whatif.status_code == 200
    rescore_run = whatif.json()["run_id"]
    assert whatif.json()["version"] == 3
    rescored = seeded_client.get(f"/runs/{rescore_run}", headers=headers).json()
    assert rescored["status"] == "completed", rescored
    assert rescored["verdict"]["version"] == 3
    versions = seeded_client.get(f"/ideas/{idea_id}/versions", headers=headers).json()
    assert "[Change applied:" in versions[-1]["text"]


def test_rate_limit_returns_429(
    gateway_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from services.gateway.app import create_app

    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    get_settings.cache_clear()
    client = TestClient(create_app())
    codes = [
        client.post("/auth/login", json={"email": "a@b.co", "password": "x" * 10}).status_code
        for _ in range(4)
    ]
    assert codes[-1] == 429
    assert all(c != 429 for c in codes[:3])
    assert client.get("/health").status_code == 200  # probes are never limited


def test_http_service_mode_calls_each_module_api(
    seeded_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SERVICE_MODE=http: M6, M8, M9, M11, M12 and M13 are each called over their own API."""
    import services.ideation.app as ideation
    import services.validators.app as validators
    from services.agentops.app import app as agentops_app
    from services.common.clients import ServiceClients
    from services.critic.app import app as critic_app
    from services.kb.app import app as kb_app
    from services.orchestrator.workflow import run_validate_workflow
    from services.verdict.app import app as verdict_app
    from tests.test_agents_behavior import _profile

    monkeypatch.setenv("SERVICE_MODE", "http")
    get_settings.cache_clear()
    apps = {
        get_settings().kb_service_url: TestClient(kb_app),
        get_settings().critic_service_url: TestClient(critic_app),
        get_settings().verdict_service_url: TestClient(verdict_app),
        get_settings().agentops_service_url: TestClient(agentops_app),
        get_settings().ideation_service_url: TestClient(ideation.app),
        get_settings().validators_service_url: TestClient(validators.app),
    }
    called: list[str] = []

    def fake_post(
        self: ServiceClients,
        base_url: str,
        path: str,
        payload: dict[str, Any],
        timeout: float | None = None,
    ) -> Any:
        called.append(path)
        resp = apps[base_url].post(path, json=payload)
        assert resp.status_code < 400, resp.text
        return resp.json()

    monkeypatch.setattr(ServiceClients, "_post", fake_post)
    ids = _all_evidence_ids()
    factory = _install_llm(ids)
    agent_llm = factory()
    # The agent containers build their own client; give them the replay one
    monkeypatch.setattr(ideation, "LLMClient", lambda: agent_llm)
    monkeypatch.setattr("services.validators.scorers.LLMClient", lambda: agent_llm)
    with get_session_factory()() as db:
        result = run_validate_workflow(
            db,
            run_id="run_http",
            idea_id="idea_http",
            version=1,
            title="Offline flaky test detector",
            description="Finds flaky CI tests from local GitHub Actions logs.",
            target_user="students",
            profile=_profile(),
            estimated_hours=60,
            budget_usd=0.5,
            llm_client=factory(),
        )
    assert result.status == "completed"
    assert result.verdict is not None
    assert {"/search", "/score-idea", "/challenge", "/check", "/verdict", "/trace"} <= set(called)


def test_evidence_sources_resolves_citation_urls(seeded_client: TestClient) -> None:
    """GET /evidence/sources maps evidence ids to their card URLs for the verdict card links."""
    from services.common.database import get_session_factory
    from services.common.models import EvidenceChunk
    from sqlalchemy import select

    with get_session_factory()() as db:
        known = list(db.scalars(select(EvidenceChunk.id).limit(2)).all())
    assert len(known) == 2

    assert seeded_client.get("/evidence/sources", params={"ids": known}).status_code == 401
    headers = _login(seeded_client, "sources@nu.edu.pk")
    resp = seeded_client.get(
        "/evidence/sources",
        params={"ids": [*known, "card_missing#c0", "profile#hours"]},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == set(known)  # unknown and profile ids are left out
    assert all(url.startswith(("http://", "https://")) for url in body.values())
    # The id list is required and capped
    assert seeded_client.get("/evidence/sources", headers=headers).status_code == 422
    too_many = [f"card_x#c{i}" for i in range(51)]
    resp = seeded_client.get("/evidence/sources", params={"ids": too_many}, headers=headers)
    assert resp.status_code == 422
