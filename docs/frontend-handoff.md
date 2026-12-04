# Frontend Handoff — M1 Web UI (owner: Taaha Urfan, `T-Urfan`)

The backend API is complete and tested. This document is everything needed to build the web
interface on top of it. Commit from your own GitHub account so the history matches the
contribution table; open pull requests into `dev` and ask Member 1 (`m-aun-005`) to review.

## Requirements from the spec (Project.pdf §2, §4; Guide §3, §12)

- **Only entrance is the gateway.** The browser talks to the gateway API only — never to the
  model, scouts or other services directly.
- **API address set at runtime**, not baked into the build and never `localhost` in the image.
  Suggested: the container writes `/config.js` (`window.API_BASE_URL = "..."`) from an
  environment variable at start-up; on Kubernetes it will be `/api` behind the Ingress.
- **Component tests** for the UI (they run in GitHub Actions on every PR).
- **Own Dockerfile** (`services/ui/Dockerfile`): multi-stage, non-root, pinned versions, e.g.
  build with Node and serve the static files with nginx (unprivileged image) on port 8080/80.
- Planned stack in `docs/architecture.md`: React + TypeScript + Vite + Tailwind (your choice).

## Screens (U1–U10) and the endpoints behind them

All requests except register/login send `Authorization: Bearer <access_token>`.
Full request/response schemas: run the backend and open `http://localhost:8000/docs`
(OpenAPI JSON at `/openapi.json`, usable to generate TypeScript types).

| Screen | User story | Endpoints |
|---|---|---|
| Sign up / log in | U1 | `POST /auth/register {email, password(>=8)}` → 201; `POST /auth/login` → `{access_token, expires_in_minutes}` |
| Profile (editable) | U1 | `GET /profile`, `PUT /profile {skills[], hours_per_week, weeks_available, team_size, compute: laptop\|free_gpu\|paid, goal: startup\|portfolio\|course_project, interests[]}` |
| Discover | U2 | `POST /discover {niche?, constraints?, max_ideas 1-10}` → `{run_id}`; when completed, `GET /runs/{id}` has `results[]` (rank, idea_id, title, description, verdict, stability, score, confidence, reason) |
| Validate (own idea) | U5 | `POST /validate {title, description, target_user?, estimated_hours?}` → `{run_id, idea_id}` |
| Live progress | U3 | `GET /runs/{id}/events` (Server-Sent Events, see below) |
| Clarifying question | U5 | When status is `awaiting_answer`: show `pending_question`; `POST /runs/{id}/answer {answer}`. `pending_question_key` is `estimated_hours` (number) or `target_user` (text) |
| Approval prompt | U4 | When status is `awaiting_approval`: show `pending_approval_action` and `pending_approval_cost_usd`; `POST /runs/{id}/approve {decision: approve\|decline}` |
| Verdict card | U6, U10 | `GET /runs/{id}` → `verdict`: verdict, stability, score, confidence, `gates` (evidence/feasibility/risk/duplicate + reasons), `scores[]` (dimension, score, confidence, evidence_ids, reason), weights, thresholds, `summary_reason`, `sensitivity`, `versions` |
| What would make this GO? | U7 | Options are in `verdict.what_would_make_go[]` (change, new_score, new_verdict); apply with `POST /ideas/{id}/whatif {dimension, delta, apply: true}` → version N+1 with the engine's projected verdict; when a model is configured, its `run_id` is a re-score run — poll `GET /runs/{run_id}` for the final verdict |
| Challenge | U8 | `POST /ideas/{id}/challenge {claim_dimension}` or `{objections: [{dimension, claim, evidence_ids[]}]}` → `{verdict, checks[] (action: defended\|removed\|accepted\|discarded, reason), new_version_created}` |
| History | U9 | `GET /ideas`, `GET /ideas/{id}/versions` |
| Compare | U9 | `GET /compare?left_id=..&right_id=..` → both versions + `dimension_diffs` |

Run status values: `queued`, `running`, `awaiting_answer`, `awaiting_approval`, `completed`,
`failed` (see `error`), `stopped` (approval declined).

**INSUFFICIENT EVIDENCE (U10):** show `summary_reason` and the failed gate reasons — the card must
say what was missing and must not show a guess.

**Evidence links:** `evidence_ids` look like `card_xxxx#c0`; ids starting with `profile#` refer
to the student's profile.

## Live progress (Server-Sent Events)

`GET /runs/{id}/events` streams:
- `event: step` with `{step_id, agent, step, message, cost_usd, ts}` for each agent step
  (`cost_usd` is the running total — show it as spend);
- `event: status` once, at the end, with `{status, cost_usd, pending_question,
  pending_approval_action, pending_approval_cost_usd}` — then the stream closes. Reconnect after
  answering or approving.

The browser's built-in `EventSource` **cannot send the Authorization header**. Use a fetch-based
SSE client (e.g. `@microsoft/fetch-event-source`) or read the stream with `fetch` + `ReadableStream`.

## Errors and limits

Errors are `{"error": {"code", "message", "details"}}`. `401` → log in again; `422` → show the
field errors from `details.errors`; `429` → rate limited (`Retry-After` header).

## Running the backend locally

Follow the README quick start (Python 3.12 venv, `pip install -r requirements-dev.txt`), then:

Create `.env` once (it is git-ignored; never commit it):

```bash
cp .env.example .env
```

In `.env` set `DATABASE_URL=sqlite:///./local_dev.db`, `SERVICE_MODE=inprocess`,
`LLM_PROVIDER=groq`, `LLM_BASE_URL=https://api.groq.com/openai/v1`,
`LLM_MODEL=openai/gpt-oss-120b` and `LLM_API_KEY=<your own Groq key>`. Then, once:

```bash
alembic upgrade head && python -m jobs.ingestion.snapshot_kb load
```

This creates `local_dev.db` and loads the knowledge base (2,057 cards) from the snapshot in the
repo — no files are needed from anyone. Start the API (every time):

```bash
uvicorn services.gateway.app:app --reload --port 8000
```

Check: `http://localhost:8000/health`, then `http://localhost:8000/docs`.

- Agent runs (Discover, Validate without scores) need the `LLM_API_KEY`. Without one they end as
  `failed` with a clear message. Groq's free tier has a daily token limit, so test with a few runs.
- **Building without a model:** `POST /validate` also accepts all six `scores` plus `n_sources`,
  `n_platforms`, `estimated_hours` — the verdict engine runs instantly with no model, which is
  ideal for developing the verdict card, challenge, what-if and compare screens.
- CORS is open for local development, so a Vite dev server on another port works.

## Screenshots this part owns (Project.pdf §6)

The interface: profile, Discover results, verdict card, challenge, what-if version 2, and an
INSUFFICIENT EVIDENCE card.
