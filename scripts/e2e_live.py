"""Live end-to-end run against a running gateway with a real LLM (evidence for U1-U10, AO01-AO03).

Drives the public API exactly like the UI would: register -> profile -> Validate (answers the
clarifying question, approves the budget if asked) -> live events -> challenge -> what-if
version 2 -> Discover -> compare, then reads the run trace, dashboard and drift report from M13.
Every response is saved under docs/evidence/logs/ with a summary in E2E00_summary.md.

Local (SERVICE_MODE=inprocess, LLM key in .env), two terminals:

    uvicorn services.gateway.app:app --port 8000
    uvicorn services.agentops.app:app --port 8009

    python scripts/e2e_live.py

On minikube: python scripts/e2e_live.py --api http://<ingress-host>/api --agentops ""
(M13 is not exposed through the Ingress; read its endpoints with kubectl port-forward).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

TERMINAL = {"completed", "failed", "stopped"}

# The default idea is in an area the knowledge base covers (AI coding agents, developer tools), so
# the scorers find evidence. An idea the KB does not cover ends INSUFFICIENT_EVIDENCE (U10), e.g.
#   --title "Study-group matcher for university courses" --description "..."
IDEA = {
    "title": "Review dashboard for pull requests written by AI coding agents",
    "description": (
        "A web dashboard that groups pull requests opened by AI coding agents, shows what each "
        "agent changed and why, runs the tests and highlights risky files, so a developer can "
        "review a day of agent output in minutes instead of reading every diff."
    ),
}
PROFILE = {
    "skills": ["python", "fastapi", "react", "sql"],
    "hours_per_week": 10,
    "weeks_available": 12,
    "team_size": 1,
    "compute": "laptop",
    "goal": "portfolio",
    "interests": ["education", "productivity"],
}
ANSWERS = {
    "estimated_hours": "80",
    "target_user": "Developers and small teams who let AI coding agents open pull requests",
}


class Session:
    def __init__(self, api: str, out_dir: Path, timeout_s: float) -> None:
        self.client = httpx.Client(base_url=api.rstrip("/"), timeout=60.0)
        self.out_dir = out_dir
        self.timeout_s = timeout_s
        self.summary: list[str] = []
        self.headers: dict[str, str] = {}

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        resp = self.client.request(method, path, headers=self.headers, **kwargs)
        if resp.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {resp.status_code}: {resp.text[:500]}")
        return resp.json() if resp.content else None

    def save(self, name: str, data: Any) -> None:
        path = self.out_dir / f"{name}.json"
        path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        print(f"  saved {path}")

    def log(self, line: str) -> None:
        print(line)
        self.summary.append(line)

    def wait_for_run(self, run_id: str) -> dict[str, Any]:
        """Poll a run; answer clarifying questions and approve budget requests on the way."""
        deadline = time.monotonic() + self.timeout_s
        handled: list[dict[str, Any]] = []
        while True:
            run = self.call("GET", f"/runs/{run_id}")
            status = run["status"]
            if status in TERMINAL:
                run["_handled"] = handled
                return dict(run)
            if status == "awaiting_answer":
                key = run.get("pending_question_key") or ""
                answer = ANSWERS.get(key, ANSWERS["target_user"])
                self.log(f"  - question ({key}): {run['pending_question']} -> answered {answer!r}")
                handled.append({"question": run["pending_question"], "key": key, "answer": answer})
                self.call("POST", f"/runs/{run_id}/answer", json={"answer": answer})
            elif status == "awaiting_approval":
                self.log(
                    f"  - approval: {run['pending_approval_action']} "
                    f"(${run['pending_approval_cost_usd']}) -> approve"
                )
                handled.append(
                    {
                        "approval": run["pending_approval_action"],
                        "cost_usd": run["pending_approval_cost_usd"],
                    }
                )
                self.call("POST", f"/runs/{run_id}/approve", json={"decision": "approve"})
            if time.monotonic() > deadline:
                raise TimeoutError(f"run {run_id} still {status} after {self.timeout_s:.0f}s")
            time.sleep(3)

    def events(self, run_id: str) -> str:
        """Read the Server-Sent Events stream of a finished run (it closes after `status`)."""
        with self.client.stream(
            "GET", f"/runs/{run_id}/events", headers=self.headers, timeout=60.0
        ) as resp:
            resp.raise_for_status()
            return "".join(resp.iter_text())


def _verdict_line(v: dict[str, Any] | None) -> str:
    if not v:
        return "no verdict"
    return (
        f"{v['verdict']} ({v['stability']}), score {v['score']}, confidence {v['confidence']}, "
        f"gates {v['gates']['evidence']}/{v['gates']['feasibility']}/{v['gates']['risk']}/"
        f"{v['gates']['duplicate']}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--agentops", default="http://localhost:8009", help='"" to skip M13')
    parser.add_argument("--out-dir", default="docs/evidence/logs")
    parser.add_argument("--max-ideas", type=int, default=2, help="Discover size (LLM tokens)")
    parser.add_argument("--timeout", type=float, default=900.0, help="seconds per run")
    parser.add_argument("--skip-discover", action="store_true")
    parser.add_argument("--title", default=IDEA["title"])
    parser.add_argument("--description", default=IDEA["description"])
    parser.add_argument("--target-user", default=ANSWERS["target_user"])
    args = parser.parse_args(argv)
    ANSWERS["target_user"] = args.target_user

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    s = Session(args.api, out_dir, args.timeout)
    started = datetime.now(UTC)
    commit = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
    ).stdout.strip()
    s.log(f"# Live end-to-end run — {started:%Y-%m-%d %H:%M} UTC, commit {commit}, API {args.api}")
    s.log("")

    health = s.call("GET", "/health")
    s.log(f"1. Gateway health: {health}")

    email = f"e2e-{started:%Y%m%d%H%M%S}@example.com"
    password = "e2e-password-123"
    s.call("POST", "/auth/register", json={"email": email, "password": password})
    token = s.call("POST", "/auth/login", json={"email": email, "password": password})
    s.headers = {"Authorization": f"Bearer {token['access_token']}"}
    s.log(f"2. U1: registered and logged in as {email}")
    profile = s.call("PUT", "/profile", json=PROFILE)
    s.save("E2E01_profile", profile)
    s.log(f"3. U1: profile saved (goal {profile['goal']}, {profile['hours_per_week']} h/week)")

    t0 = time.monotonic()
    created = s.call(
        "POST", "/validate", json={"title": args.title, "description": args.description}
    )
    run_id, idea_id = created["run_id"], created["idea_id"]
    s.log(f"4. U5: Validate started: run {run_id}, idea {idea_id}")
    run = s.wait_for_run(run_id)
    s.log(
        f"   finished {run['status']} in {time.monotonic() - t0:.0f}s, "
        f"cost ${run['cost_usd']:.4f} of ${run['budget_usd']}"
    )
    if run["status"] != "completed":
        s.log(f"   error: {run.get('error')}")
    s.log(f"   U6 verdict: {_verdict_line(run.get('verdict'))}")
    s.save("E2E02_validate-run", run)
    stream = s.events(run_id)
    (out_dir / "E2E03_validate-events.txt").write_text(stream, encoding="utf-8")
    s.log(f"5. U3: live event stream: {stream.count('event: step')} step events + final status")

    if run["status"] == "completed":
        weakest = (run["verdict"] or {}).get("weakest_dimension") or "competition"
        challenge = s.call(
            "POST", f"/ideas/{idea_id}/challenge", json={"claim_dimension": weakest}
        )
        s.save("E2E04_challenge", challenge)
        actions = [c["action"] for c in challenge["checks"]]
        s.log(
            f"6. U8: challenged the {weakest} claim -> critic {actions}, "
            f"new version: {challenge['new_version_created']}"
        )
        whatif = s.call(
            "POST",
            f"/ideas/{idea_id}/whatif",
            json={"dimension": weakest, "delta": 1.0, "apply": True},
        )
        s.save("E2E05_whatif-v2", whatif)
        s.log(
            f"7. U7: what-if {weakest} +1 -> version {whatif['version']}: "
            f"{whatif['verdict']} ({whatif['stability']}), score {whatif['score']}"
        )
        if whatif.get("run_id") and whatif["run_id"] != run_id:
            rescore = s.wait_for_run(whatif["run_id"])
            s.save("E2E06_whatif-rescore-run", rescore)
            s.log(f"   re-score run {rescore['status']}: {_verdict_line(rescore.get('verdict'))}")
        versions = s.call("GET", f"/ideas/{idea_id}/versions")
        s.log(f"8. U9: history has {len(versions)} version(s) of the idea")

    discover_idea_ids: list[str] = []
    if not args.skip_discover:
        t0 = time.monotonic()
        created = s.call(
            "POST",
            "/discover",
            json={"niche": "developer-tools", "max_ideas": args.max_ideas},
        )
        drun = s.wait_for_run(created["run_id"])
        s.save("E2E07_discover-run", drun)
        s.log(
            f"9. U2: Discover {drun['status']} in {time.monotonic() - t0:.0f}s, "
            f"cost ${drun['cost_usd']:.4f}, {len(drun['results'])} ranked idea(s)"
        )
        if drun["status"] != "completed":
            s.log(f"   error: {drun.get('error')}")
        for item in drun["results"]:
            s.log(
                f"   #{item['rank']} {item['title']}: {item['verdict']} ({item['stability']}), "
                f"score {item['score']}"
            )
            discover_idea_ids.append(item["idea_id"])

    if run["status"] == "completed" and discover_idea_ids:
        compare = s.call(
            "GET", "/compare", params={"left_id": idea_id, "right_id": discover_idea_ids[0]}
        )
        s.save("E2E08_compare", compare)
        s.log(f"10. U9: compared two ideas, dimension differences {compare['dimension_diffs']}")

    if args.agentops:
        ops = httpx.Client(base_url=args.agentops.rstrip("/"), timeout=30.0)
        try:
            trace = ops.get(f"/runs/{run_id}/trace").json()
            s.save("AO01_trace", trace)
            agents = sorted({r["agent"] for r in trace})
            s.log(f"11. M13 trace of the Validate run: {len(trace)} steps, agents {agents}")
            dashboard = ops.get("/dashboard").json()
            s.save("AO02_dashboard", dashboard)
            s.log(
                f"    dashboard: {dashboard.get('verdicts_total')} verdicts, "
                f"cost/verdict ${dashboard.get('cost_per_verdict_usd')}, "
                f"cache hit rate {dashboard.get('cache_hit_rate')}"
            )
            drift = ops.get("/drift").json()
            s.save("AO03_drift-report", drift)
            s.log(f"    drift report saved ({', '.join(sorted(drift)[:6])})")
            (out_dir / "AO02_metrics.txt").write_text(ops.get("/metrics").text, encoding="utf-8")
        except httpx.HTTPError as exc:
            s.log(f"11. M13 not reachable at {args.agentops}: {exc}")

    (out_dir / "E2E00_summary.md").write_text("\n".join(s.summary) + "\n", encoding="utf-8")
    print(f"Summary written to {out_dir / 'E2E00_summary.md'}")
    return 0 if run["status"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
