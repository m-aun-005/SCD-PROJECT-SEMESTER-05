# Idea Generator with Go / No-Go (CS4032)

An interactive multi-agent decision-support system for evaluating student software, startup, portfolio, and course project ideas.

## Current Implemented Foundation
- **Documentation**: `docs/requirements-matrix.md`, `docs/project-understanding.md`, `docs/architecture.md`, `docs/development-roadmap.md`
- **Database & Migrations (M2)**: 16 SQLAlchemy ORM models covering Application Data + Knowledge Base tables, with Alembic migrations (`alembic/`).
- **API Gateway (M1)**: FastAPI layered app (`routes/`, `services/`, `repositories/`) with JWT auth, student profile management, idea versioning, comparison, runs/SSE events, challenge, what-if, `/health`, `/ready`, `/metrics`.
- **Deterministic Verdict Engine (M11)**: Pure Python rules engine (`services/verdict/`) with 4 hard gates, goal-specific weights, thresholds, confidence check, 14-run sensitivity analysis (`BORDERLINE` detection), `Challenge`, and `What-if`, plus standalone `POST /verdict` and `POST /whatif` APIs.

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
