from fastapi.testclient import TestClient
from services.common.cache import build_verdict_cache_key


def _register_and_login(client: TestClient, email: str = "student@nu.edu.pk") -> str:
    reg = client.post("/auth/register", json={"email": email, "password": "strongpassword123"})
    assert reg.status_code == 201
    login = client.post("/auth/login", json={"email": email, "password": "strongpassword123"})
    assert login.status_code == 200
    return str(login.json()["access_token"])


def _sample_scores() -> list[dict[str, object]]:
    return [
        {
            "dimension": "demand_pain",
            "score": 3.5,
            "confidence": 0.8,
            "evidence_ids": ["card_1#c0"],
            "reason": "Recurring complaint",
        },
        {
            "dimension": "competition",
            "score": 2.0,
            "confidence": 0.75,
            "evidence_ids": ["card_2#c0"],
            "reason": "Moderate competition",
        },
        {
            "dimension": "differentiation",
            "score": 3.0,
            "confidence": 0.8,
            "evidence_ids": ["card_3#c0"],
            "reason": "Clear local-first wedge",
        },
        {
            "dimension": "feasibility",
            "score": 4.0,
            "confidence": 0.85,
            "evidence_ids": ["profile#hours"],
            "reason": "Fits student hours",
        },
        {
            "dimension": "risk",
            "score": 3.5,
            "confidence": 0.8,
            "evidence_ids": ["card_4#c0"],
            "reason": "Public APIs only",
        },
        {
            "dimension": "learning",
            "score": 4.5,
            "confidence": 0.9,
            "evidence_ids": ["profile#goal"],
            "reason": "Strong portfolio value",
        },
    ]


def test_health_ready_and_metrics(gateway_client: TestClient) -> None:
    health = gateway_client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    ready = gateway_client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"]["database"] is True

    metrics = gateway_client.get("/metrics")
    assert metrics.status_code == 200
    assert metrics.json()["runs_total"] == 0


def test_auth_and_profile_lifecycle(gateway_client: TestClient) -> None:
    assert gateway_client.get("/profile").status_code == 401

    token = _register_and_login(gateway_client)
    headers = {"Authorization": f"Bearer {token}"}

    # Duplicate email fails with 409
    dup = gateway_client.post(
        "/auth/register", json={"email": "student@nu.edu.pk", "password": "strongpassword123"}
    )
    assert dup.status_code == 409

    prof1 = gateway_client.get("/profile", headers=headers)
    assert prof1.status_code == 200
    assert prof1.json()["version"] == 1

    updated = gateway_client.put(
        "/profile",
        headers=headers,
        json={
            "skills": ["python", "fastapi", "react"],
            "hours_per_week": 15,
            "weeks_available": 12,
            "team_size": 2,
            "compute": "free_gpu",
            "goal": "portfolio",
            "interests": ["devtools", "ai"],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    assert updated.json()["team_size"] == 2


def test_cache_key_includes_profile_and_rubric_versions() -> None:
    k1 = build_verdict_cache_key(
        idea_id="idea_1", version=1, profile_version=1, rubric_version="r1", config_version="m11@v1"
    )
    k2 = build_verdict_cache_key(
        idea_id="idea_1", version=1, profile_version=2, rubric_version="r1", config_version="m11@v1"
    )
    k3 = build_verdict_cache_key(
        idea_id="idea_1", version=1, profile_version=1, rubric_version="r2", config_version="m11@v1"
    )
    assert k1 != k2
    assert k1 != k3


def test_validate_clarify_whatif_challenge_and_compare(gateway_client: TestClient) -> None:
    token = _register_and_login(gateway_client, "team@nu.edu.pk")
    headers = {"Authorization": f"Bearer {token}"}

    # Validate without estimated_hours pauses for clarifying question
    val1 = gateway_client.post(
        "/validate",
        headers=headers,
        json={
            "title": "CI Log Triage Assistant",
            "description": "Summarizes failing CI logs locally for solo devs.",
            "target_user": "developers",
            "n_sources": 5,
            "n_platforms": 3,
            "scores": _sample_scores(),
        },
    )
    assert val1.status_code == 202
    run_id = val1.json()["run_id"]
    idea_id = val1.json()["idea_id"]

    status1 = gateway_client.get(f"/runs/{run_id}", headers=headers)
    assert status1.status_code == 200
    assert status1.json()["status"] == "awaiting_answer"
    assert status1.json()["pending_question"] is not None

    # Answer clarifying question -> completes with deterministic verdict
    answered = gateway_client.post(
        f"/runs/{run_id}/answer",
        headers=headers,
        json={"answer": "60"},
    )
    assert answered.status_code == 200
    assert answered.json()["status"] == "completed"
    # Worked example scores (70.5): GO under the spec's T_go 70, PIVOT under the tuned
    # T_go 71 in config/verdict.yaml (ADR-0005); BORDERLINE either way
    assert answered.json()["verdict"]["verdict"] == "PIVOT"
    assert answered.json()["verdict"]["stability"] == "BORDERLINE"

    # Stream SSE events
    events = gateway_client.get(f"/runs/{run_id}/events", headers=headers)
    assert events.status_code == 200
    assert "event: step" in events.text

    # Apply What-if -> creates version 2
    whatif = gateway_client.post(
        f"/ideas/{idea_id}/whatif",
        headers=headers,
        json={"dimension": "competition", "delta": 1.0, "apply": True},
    )
    assert whatif.status_code == 200
    assert whatif.json()["version"] == 2
    # Competition +1 -> 73.5: the what-if turns the PIVOT into a GO (still within 3 of T_go)
    assert whatif.json()["verdict"] == "GO"
    assert whatif.json()["stability"] == "BORDERLINE"

    # Challenge with evidence that is not in the knowledge base -> critic discards it,
    # nothing changes and no new version is created
    challenge = gateway_client.post(
        f"/ideas/{idea_id}/challenge",
        headers=headers,
        json={
            "objections": [
                {
                    "dimension": "demand_pain",
                    "claim": "Smaller pain than claimed",
                    "evidence_ids": ["card_9#c0"],
                    "critic_accepted": True,
                }
            ]
        },
    )
    assert challenge.status_code == 200
    body = challenge.json()
    assert body["new_version_created"] is False
    assert body["checks"][0]["action"] == "discarded"
    assert body["verdict"]["version"] == 2

    # Challenge a claim whose evidence ids do not exist -> the critic removes it (version 3)
    removed = gateway_client.post(
        f"/ideas/{idea_id}/challenge",
        headers=headers,
        json={"claim_dimension": "competition"},
    )
    assert removed.status_code == 200
    assert removed.json()["checks"][0]["action"] == "removed"
    assert removed.json()["new_version_created"] is True
    assert removed.json()["verdict"]["version"] == 3
    removed_scores = {s["dimension"]: s for s in removed.json()["verdict"]["scores"]}
    assert removed_scores["competition"]["confidence"] == 0.0

    versions = gateway_client.get(f"/ideas/{idea_id}/versions", headers=headers)
    assert versions.status_code == 200
    assert len(versions.json()) == 3

    # Second idea + compare
    val2 = gateway_client.post(
        "/validate",
        headers=headers,
        json={
            "title": "Campus Study Room Finder",
            "description": "Live occupancy finder for campus study spaces.",
            "estimated_hours": 40,
            "n_sources": 4,
            "n_platforms": 2,
            "scores": _sample_scores(),
        },
    )
    assert val2.status_code == 202
    idea2_id = val2.json()["idea_id"]

    ideas = gateway_client.get("/ideas", headers=headers)
    assert ideas.status_code == 200
    assert len(ideas.json()) == 2

    comp = gateway_client.get(
        f"/compare?left_id={idea_id}&right_id={idea2_id}", headers=headers
    )
    assert comp.status_code == 200
    assert "demand_pain" in comp.json()["dimension_diffs"]


def test_discover_without_language_model_fails_clearly(gateway_client: TestClient) -> None:
    token = _register_and_login(gateway_client, "disc@nu.edu.pk")
    headers = {"Authorization": f"Bearer {token}"}

    disc = gateway_client.post("/discover", headers=headers, json={"niche": "devtools"})
    assert disc.status_code == 202
    run_id = disc.json()["run_id"]

    status = gateway_client.get(f"/runs/{run_id}", headers=headers).json()
    assert status["status"] == "failed"
    assert "No language model configured" in status["error"]

    # Approving a run that is not waiting for approval is rejected
    apr = gateway_client.post(
        f"/runs/{run_id}/approve",
        headers=headers,
        json={"decision": "approve", "action": "deep_search"},
    )
    assert apr.status_code == 400
