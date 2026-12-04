# Idea Generator with Go / No-Go (CS4032)

An interactive multi-agent decision-support system for evaluating student software, startup, portfolio, and course project ideas.

## Current Implemented Foundation
- **Documentation**: `docs/requirements-matrix.md`, `docs/project-understanding.md`, `docs/architecture.md`, `docs/development-roadmap.md`
- **Database & Migrations (M2)**: 16 SQLAlchemy ORM models covering Application Data + Knowledge Base tables, with Alembic migrations (`alembic/`).
- **API Gateway (M1)**: FastAPI layered app (`routes/`, `services/`, `repositories/`) with JWT auth, student profile management, idea versioning, comparison, runs/SSE events, challenge, what-if, `/health`, `/ready`, `/metrics`.
- **Deterministic Verdict Engine (M11)**: Pure Python rules engine (`services/verdict/`) with 4 hard gates, goal-specific weights, thresholds, confidence check, 14-run sensitivity analysis (`BORDERLINE` detection), `Challenge`, and `What-if`, plus standalone `POST /verdict` and `POST /whatif` APIs.

- **Agents end to end (M3–M13)**: Discover and Validate run as resumable state machines (`services/orchestrator/`), with live progress (`GET /runs/{id}/events`), clarifying questions (`POST /runs/{id}/answer`), budget approvals (`POST /runs/{id}/approve`), challenge and what-if re-scoring. Set `LLM_API_KEY` (any OpenAI-compatible provider) for live agents; without a model, agent runs fail clearly instead of guessing, and the manual-scores path of `/validate` still works.

## Team guides

- Member 2 (Taaha Urfan) starts with [`docs/START-HERE-taaha.md`](docs/START-HERE-taaha.md): order of work, rules, and links to the
  [deployment guide](docs/deployment-guide.md) and the [frontend handoff](docs/frontend-handoff.md).

## Deploying to Kubernetes

Step-by-step guide (tools, cluster, Jenkins, evidence): [`docs/deployment-guide.md`](docs/deployment-guide.md).
Short version on minikube with Calico: create the namespace and `app-secrets`, then `./scripts/deploy_minikube.sh`.

## Evaluation

```bash
python -m eval.behaviour.run_behaviour_eval   # agent behaviour: injection, invalid JSON, timeout, empty source, budget
python -m eval.run_nightly                     # retrieval + verdict agreement + behaviour vs eval/baseline.json
python -m eval.verdict.tune_and_eval           # before/after confusion matrices for threshold tuning
```

## Quick Start (Lightweight Local Development)

1. **Create & activate virtual environment**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements-dev.txt
   ```

2. **Run tests, lint, and type-checking**
   ```bash
   pytest -q
   ruff check .
   mypy services
   ```

3. **Run M11 Verdict Engine standalone**
   ```bash
   uvicorn services.verdict.app:app --reload --port 8001
   ```

4. **Run M1 Gateway with SQLite (ultra-lightweight, no Docker required)**
   ```bash
   export DATABASE_URL="sqlite:///./local_dev.db"
   alembic upgrade head
   uvicorn services.gateway.app:app --reload --port 8000
   ```

5. **Run with Docker Compose (PostgreSQL + Gateway + Verdict)**
   ```bash
   cp .env.example .env
   docker compose up --build postgres gateway verdict
   ```
   Add `--profile cache` when Redis is needed.
