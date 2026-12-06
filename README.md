# Idea Generator with Go / No-Go (CS4032)

An interactive multi-agent system that helps students choose a project: **Discover** proposes ideas that fit their profile, and **Validate** returns GO, PIVOT, NO-GO or INSUFFICIENT EVIDENCE with the evidence behind it.

## What is in the repository

| Module | Where | Run / check |
|---|---|---|
| M1 Web UI | `services/ui/` (React + TypeScript + Vite) | `cd services/ui && npm ci && npm run dev`, `npm test` |
| M1 API gateway, M2 Postgres + Redis cache | `services/gateway/`, `services/common/`, `alembic/` | `uvicorn services.gateway.app:app --port 8000` |
| M3 orchestrator (Discover / Validate state machines) | `services/orchestrator/` | runs inside the gateway locally, own pod on Kubernetes |
| M4 scouts, M5 tool layer | `services/scouts/`, `services/tools/` | `python -m services.scouts.cli --source hn --ingest` |
| M6 knowledge base, M6i ingestion | `services/kb/`, `jobs/ingestion/` | 2,057-card snapshot in `jobs/ingestion/snapshot/` |
| M7 niche and trend analyst | `services/analyst/` | `GET /niches`, `GET /gaps` |
| M8 idea agents, M9 scorers, M12 critic | `services/ideation/`, `services/validators/`, `services/critic/` | used by M3; own pods on Kubernetes (ADR-0007) |
| M10 scoring model, M10t fine-tuning | `services/scorer/`, `services/model_server/`, `jobs/finetune/` | model: GitHub release `scorer-lora-v2` |
| M11 verdict engine | `services/verdict/`, rules in `config/verdict.yaml` (ConfigMap) | `uvicorn services.verdict.app:app --port 8001` |
| M13 AgenticOps | `services/agentops/` | `uvicorn services.agentops.app:app --port 8009`, then `/dashboard/page` |
| M14 platform | `k8s/`, `Jenkinsfile`, `.github/workflows/`, `docker-compose.yml` | `docs/deployment-guide.md` |

[Project report (PDF)](output/pdf/CS4032-Idea-Validator-Report.pdf) ·
[Screenshot index](docs/evidence/screenshots/README.md) ·
[Project status](docs/project-status.md) ·
[Design decisions](docs/decisions/)

The web UI has a **Chat** screen: describe an idea, watch the agents work, answer their question or
approval request in the thread, and read the verdict card. Chats are saved per idea.

**Caching and the vector store.** Verdicts and retrieval results are cached in Redis; without a
running Redis nothing is cached and everything else still works. Qdrant is used when
`QDRANT_ENABLED=true` (on in Kubernetes); otherwise vector scores are computed in the process.
To use both on a laptop, first finish the local setup below. Then set these in `.env` (the example file
uses container host names):

```ini
REDIS_URL=redis://localhost:6379/0
QDRANT_URL=http://localhost:6333
QDRANT_ENABLED=true
```

Start them and fill Qdrant, with the virtual environment active, then restart the API:

```bash
docker compose --profile cache --profile vector up -d redis qdrant
```

```bash
python -m jobs.ingestion.snapshot_kb sync
```

## Start the whole system locally (no Docker)

Needs Python 3.12 and Node.js 22.12 or newer.

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements-dev.txt
```

```bash
cp .env.example .env
```

In `.env` change these lines. The values shown are for Groq, which the team used:

```ini
DATABASE_URL=sqlite:///./local_dev.db
LLM_PROVIDER=groq
LLM_MODEL=openai/gpt-oss-120b
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_API_KEY=<your key>
```

The example file is set up for OpenAI, so a Groq key needs all three `LLM_PROVIDER`, `LLM_MODEL` and
`LLM_BASE_URL` lines. Another OpenAI-compatible provider works with its own values. Then, once:

```bash
alembic upgrade head && python -m jobs.ingestion.snapshot_kb load --file jobs/ingestion/snapshot/kb_snapshot.jsonl.gz
```

Start the API, AgenticOps and the UI in three terminals:

```bash
uvicorn services.gateway.app:app --port 8000
```

```bash
uvicorn services.agentops.app:app --port 8009
```

```bash
cd services/ui && npm ci && npm run dev
```

Open http://localhost:5173. Without `LLM_API_KEY`, `POST /validate` with six manual scores still
returns a verdict. A scripted live run of every user story (register, Validate, challenge,
what-if, Discover, compare) that saves its evidence: `python scripts/e2e_live.py`.

## Team guides

- Member 2 (Taaha Urfan) starts with [`docs/START-HERE-taaha.md`](docs/START-HERE-taaha.md): order of work, rules, and links to the
  [deployment guide](docs/deployment-guide.md) and the [frontend handoff](docs/frontend-handoff.md).

## Deploying to Kubernetes

Step-by-step guide (tools, cluster, Jenkins, evidence): [`docs/deployment-guide.md`](docs/deployment-guide.md).
Short version on minikube with Calico: create the namespace and `app-secrets`, then `./scripts/deploy_minikube.sh`.
The evidence run used kind with Calico (Guide §4.3 allows minikube, kind or k3d).

## Evaluation

```bash
python -m eval.behaviour.run_behaviour_eval   # agent behaviour: injection, invalid JSON, timeout, empty source, budget
python -m eval.run_nightly                     # retrieval + verdict agreement + behaviour vs eval/baseline.json
python -m eval.verdict.tune_and_eval           # before/after confusion matrices for threshold tuning
```

## Tests and checks

```bash
pytest -q && ruff check . && mypy services
```

```bash
cd services/ui && npm test && npm run build
```

## Docker Compose

```bash
cp .env.example .env && docker compose up --build postgres gateway verdict ui
```

Add `--profile cache` when Redis is needed.
