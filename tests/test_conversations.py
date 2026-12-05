"""M1: the chat for an idea is saved: messages, questions, answers, verdicts and follow-ups."""

from typing import Any

from fastapi.testclient import TestClient
from services.common.schemas.verdict import DimensionName
from tests.test_runs_end_to_end import _all_evidence_ids, _login

IDEA = {
    "title": "Campus study finder",
    "description": "Help students find a quiet study room that is free right now.",
}


def _manual_scores(evidence_ids: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "dimension": dimension.value,
            "score": 4.0,
            "confidence": 0.8,
            "evidence_ids": evidence_ids[:2],
            "reason": "Supported by two cards.",
        }
        for dimension in DimensionName
    ]


def _chat(client: TestClient, headers: dict[str, str], idea_id: str) -> dict[str, Any]:
    response = client.get(f"/ideas/{idea_id}/conversation", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_chat_keeps_question_answer_verdict_and_follow_ups(seeded_client: TestClient) -> None:
    headers = _login(seeded_client, "chatter@example.com")
    body = {
        **IDEA,
        "scores": _manual_scores(_all_evidence_ids()),
        "n_sources": 4,
        "n_platforms": 2,
    }
    started = seeded_client.post("/validate", json=body, headers=headers).json()
    idea_id = started["idea_id"]

    first = _chat(seeded_client, headers, idea_id)
    assert [(t["role"], t["kind"]) for t in first["turns"]] == [
        ("user", "idea"),
        ("agent", "question"),
    ]
    assert first["turns"][0]["text"] == IDEA["description"]
    assert first["run_id"] == started["run_id"]

    answered = seeded_client.post(
        f"/runs/{started['run_id']}/answer", json={"answer": "40"}, headers=headers
    )
    assert answered.status_code == 200, answered.text
    turns = _chat(seeded_client, headers, idea_id)["turns"]
    assert [(t["role"], t["kind"]) for t in turns[2:]] == [
        ("user", "answer"),
        ("agent", "verdict"),
    ]
    assert turns[-1]["text"].startswith("Verdict: ")

    challenged = seeded_client.post(
        f"/ideas/{idea_id}/challenge", json={"claim_dimension": "demand_pain"}, headers=headers
    )
    assert challenged.status_code == 200, challenged.text
    after = _chat(seeded_client, headers, idea_id)
    assert after["verdict"]["version"] == challenged.json()["verdict"]["version"]
    turns = after["turns"]
    assert [t["kind"] for t in turns[4:]] == ["challenge", "challenge_result"]
    assert turns[4]["text"] == "Challenge the demand pain claim"
    assert [t["id"] for t in turns] == list(range(1, len(turns) + 1))


def test_chat_is_private_to_the_owner(seeded_client: TestClient) -> None:
    owner = _login(seeded_client, "owner@example.com")
    started = seeded_client.post("/validate", json=IDEA, headers=owner).json()
    stranger = _login(seeded_client, "stranger@example.com")

    response = seeded_client.get(
        f"/ideas/{started['idea_id']}/conversation", headers=stranger
    )
    assert response.status_code == 404
