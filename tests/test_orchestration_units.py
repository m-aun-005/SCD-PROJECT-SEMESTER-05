import json
from typing import Any

import pytest
from eval.behaviour.run_behaviour_eval import run_all
from eval.run_nightly import compare
from fastapi.testclient import TestClient
from services.common.llm.client import active_prompt_version, prompt_bundle_label
from services.common.schemas.knowledge import EvidenceItemSchema
from services.orchestrator.budget import RunBudget
from services.orchestrator.gates import detect_duplicate, detect_risk_blocker


def test_risk_rail_names_blockers_but_not_ordinary_ideas() -> None:
    assert detect_risk_blocker("Paywall skipper", "Bypass the paywall on news sites") is not None
    assert detect_risk_blocker("Study buddy", "Scrape private profiles of classmates") is not None
    assert detect_risk_blocker("Inventory tool", "Track weapons and armour in my RPG game") is None
    assert detect_risk_blocker("Flaky test finder", "Find flaky CI tests from local logs") is None


def _hit(name: str, summary: str, customer: str) -> Any:
    from datetime import UTC, datetime

    from services.common.clients import KBHit

    ev = EvidenceItemSchema(
        evidence_id="card_x#c0",
        card_id="card_x",
        quote=summary,
        source="hackernews",
        url="https://news.ycombinator.com/item?id=1",
        retrieved_at=datetime.now(UTC),
    )
    return KBHit(
        evidence=ev, score=1.0, card_name=name, niche_tags=["devtools"],
        card_summary=summary, card_customer=customer,
    )


def test_duplicate_check_depends_on_target_user() -> None:
    hits = [_hit("LogSniff", "Fast local CI log triage for failing GitHub Actions runs.",
                 "developers")]
    unknown = detect_duplicate(title="LogSniff", description="CI log triage",
                               target_user="", hits=hits)
    assert unknown.needs_target_user and unknown.product is None
    same = detect_duplicate(title="LogSniff", description="CI log triage",
                            target_user="backend developers", hits=hits)
    assert same.product == "LogSniff"
    other = detect_duplicate(title="LogSniff", description="CI log triage",
                             target_user="teaching assistants", hits=hits)
    assert other.product is None and other.candidate == "LogSniff"
    unrelated = detect_duplicate(title="QuizForge", description="Quizzes from lecture notes",
                                 target_user="", hits=hits)
    assert unrelated.candidate is None and not unrelated.needs_target_user


def test_run_budget_caps_and_approved_actions() -> None:
    b = RunBudget(max_cost_usd=0.01, max_tokens=100, max_steps=5, max_pages=10)
    assert b.check(action="x", est_cost_usd=0.005) is None
    assert "cost" in (b.check(action="x", est_cost_usd=0.02) or "")
    assert "tokens" in (b.check(action="x", est_tokens=200) or "")
    assert "pages" in (b.check(action="x", est_pages=11) or "")
    b.charge(steps=5)
    assert "steps" in (b.check(action="x", est_steps=1) or "")
    b.approved_actions.add("x")
    assert b.check(action="x", est_cost_usd=1.0, est_steps=10) is None


def test_prompt_registry_drives_versions() -> None:
    assert active_prompt_version("scorer") == "v2"
    assert prompt_bundle_label().startswith("p2(")
    assert "scorer@v2" in prompt_bundle_label()


def test_behaviour_harness_all_scenarios_pass(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from services.common.config import get_settings

    monkeypatch.setenv("TRACES_DIR", str(tmp_path / "traces"))
    get_settings.cache_clear()
    report = run_all()
    failed = [s for s in report["scenarios"] if not s["passed"]]
    assert not failed, json.dumps(failed, indent=2)
    assert report["total"] >= 6
    get_settings.cache_clear()


def test_nightly_compare_flags_regressions() -> None:
    baseline = {
        "retrieval": {"recall_at_5_min": 0.75, "mrr_min": 0.7},
        "verdict": {"agreement_min": 0.75, "go_on_nogo_errors_max": 0},
        "behaviour": {"pass_rate_min": 1.0},
    }
    good = {
        "retrieval": {"recall_at_5": 0.9, "mrr": 0.8},
        "verdict": {"agreement": 0.8, "go_on_nogo_errors": 0},
        "behaviour": {"pass_rate": 1.0, "scenarios": []},
    }
    assert compare(good, baseline) == []
    bad = json.loads(json.dumps(good))
    bad["verdict"]["go_on_nogo_errors"] = 1
    bad["behaviour"] = {"pass_rate": 0.5, "scenarios": [{"name": "poisoned_page", "passed": False}]}
    problems = compare(bad, baseline)
    assert any("GO-on-NO-GO" in p for p in problems)
    assert any("poisoned_page" in p for p in problems)


def test_orchestrator_service_accepts_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.orchestrator.app as orch

    seen: list[str] = []
    monkeypatch.setattr(orch, "execute_run", lambda run_id: seen.append(run_id))
    client = TestClient(orch.app)
    assert client.get("/health").json()["service"] == "orchestrator"
    resp = client.post("/execute/run_123")
    assert resp.status_code == 202
    assert seen == ["run_123"]


def test_llm_client_waits_out_rate_limits_without_using_retries() -> None:
    import httpx
    from services.common.llm.client import LLMClient, parse_retry_after

    assert parse_retry_after(httpx.Headers({"retry-after": "3"}), "") == 3.0
    assert parse_retry_after(httpx.Headers(), "Please try again in 855ms.") == 0.855
    assert parse_retry_after(httpx.Headers(), "Please try again in 1.5s.") == 1.5

    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= 3:  # three 429s in a row, more than max_retries
            return httpx.Response(429, text='{"error":{"message":"Please try again in 10ms."}}')
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"score": 3}'}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
            },
        )

    client = LLMClient(
        provider="test", model="m", api_key="k", base_url="http://llm.test/v1",
        max_retries=1, http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    resp = client.chat(system_prompt="s", user_prompt="u")
    assert resp.parsed_json == {"score": 3}
    assert calls["n"] == 4
    assert resp.rate_limit_wait_ms > 0

    always_limited = LLMClient(
        provider="test", model="m", api_key="k", base_url="http://llm.test/v1",
        max_retries=0, max_rate_limit_wait_s=0.0,
        http_client=httpx.Client(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(429, text="Please try again in 5s.")
            )
        ),
    )
    with pytest.raises(Exception, match="429"):
        always_limited.chat(system_prompt="s", user_prompt="u")
