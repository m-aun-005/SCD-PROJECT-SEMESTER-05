# System Architecture — Idea Generator with Go / No-Go

## 1. High-Level Topology

```
User (Browser / React + TypeScript + Tailwind)
  │  HTTP / SSE
  ▼
M1 API Gateway + Web UI  (Port 8000 / Ingress, HPA autoscaled)
  ├──► M2 Postgres (users, profiles, ideas, versions, verdicts, runs, approvals, traces_index)
  │       & Redis (cached verdicts & retrieval keyed by profile_version + rubric_version)
  ├──► M3 Orchestrator (Discover & Validate state machines, budgets, retries, approvals)
  │       ├──► M7 Niche & Trend Analyst (clusters, monthly trends, gaps)
  │       ├──► M8 Idea Generator (Ideator, Gap Analyst, Skeptic debate <= 3 rounds)
  │       ├──► M9 Validation Agents (4 parallel scorers -> 6 dimensions)
  │       │       └──► M10 Scoring Model (fine-tuned 1B-3B LoRA/QLoRA container, fallback to hosted LLM)
  │       ├──► M12 Critic & Guardrails (claim/evidence check, injection defense, input rail, approval gate)
  │       └──► M11 Verdict Engine (deterministic Python rules, NO LLM, ConfigMap-driven)
  └──► M6 Knowledge Base (RAG: Postgres metadata + Qdrant vector store, hybrid search + rerank)
          ▲
          │  M6i Ingestion Jobs (dedupe, chunk, embed, index)
          │
       M4 Scout Agents (HN, GitHub, Reddit, Product Hunt; CronJob + on-demand)
          │
          ▼  (ONLY M5 has internet egress via K8s NetworkPolicy)
       M5 Tool Layer (allow-list, rate limits, robots.txt, cache, prompt-injection sanitizer,
                      and the only route to the hosted LLM for M3, M8, M9; ADR-0007)

Telemetry (JSONL + HTTP) from all modules ──► M13 AgenticOps (traces, budgets, registry, evals, drift, /metrics)
```

---

## 2. Layered Backend Architecture (M1/M2 & Module Services)

Every backend module follows the layered pattern required by `Project.pdf` and `Project_Guide.pdf`:

1. **Routes (`routes/`)**: FastAPI routers, HTTP status codes, request/response validation, auth dependencies. No SQL or business logic.
2. **Services (`services/`)**: Business workflows, orchestration logic, caching rules, deterministic calculations.
3. **Repositories (`repositories/`)**: SQLAlchemy 2.0 queries and persistence operations only.
4. **Models (`models/`)**: SQLAlchemy ORM models with constraints, foreign keys, and indexes.
5. **Schemas (`schemas/`)**: Shared Pydantic v2 schemas (`shared/schemas/`) matching Guide Section 2 so every module validates JSON identically.
6. **Core (`core/`)**: Settings (`pydantic-settings`), structured JSON logging, exception hierarchy & handlers, JWT/security helpers, DB session management.

---

## 3. Repository Layout (`Project_Guide.pdf` Section 4.1)

```
.
├── README.md
├── .env.example
├── docker-compose.yml
├── Jenkinsfile
├── .github/workflows/
├── docs/
│   ├── requirements-matrix.md
│   ├── project-understanding.md
│   ├── architecture.md
│   ├── development-roadmap.md
│   ├── progress-tracker.md
│   ├── ai-usage-log.md
│   ├── contribution-table.md
│   └── decisions/
├── config/                  # Verdict weights, thresholds, floors, budgets
├── rubrics/                 # Versioned YAML rubrics for the 6 dimensions
├── eval/                    # Retrieval queries, labelled verdict sets, behaviour replay fixtures
├── jobs/                    # Ingestion (M6i), fine-tuning (M10t), evaluation jobs
├── k8s/                     # Kubernetes manifests (namespace: idea-validator)
├── services/
│   ├── common/              # Shared schemas, config, logging, exceptions, DB models
│   ├── gateway/             # M1 API Gateway (+ M2 repositories/auth/profile/ideas/runs)
│   ├── verdict/             # M11 Deterministic Verdict Engine (standalone FastAPI + library)
│   ├── orchestrator/        # M3 Workflow state machine
│   ├── scouts/              # M4 Data scouts
│   ├── tools/               # M5 Controlled internet tool layer
│   ├── kb/                  # M6 RAG Knowledge Base + M6i ingestion
│   ├── analyst/             # M7 Niche & Trend Analyst
│   ├── ideation/            # M8 Ideator, Gap Analyst, Skeptic
│   ├── validators/          # M9 Four parallel scorers
│   ├── scorer/              # M10 Fine-tuned 1B-3B scoring model container
│   ├── critic/              # M12 Critic & Guardrails
│   ├── agentops/            # M13 Tracing, budgets, registry, evals, drift
│   └── ui/                  # M1 Frontend (React + TypeScript + Vite + Tailwind)
└── tests/                   # Unit, verdict, retrieval, behaviour, integration tests
```

---

## 4. Containerization & Deployment Strategy

- **Local 8 GB WSL2 laptop**:
  - Run unit/verdict tests directly in `.venv` (SQLite/in-memory or single Postgres container).
  - Use `docker-compose.yml` with profiles (`core`, `data`, `agents`, `full`) so only needed services consume RAM.
  - Use hosted LLM API via provider abstraction; never run 1B–3B/7B models locally unless explicitly testing M10.
- **16 GB Deployment Laptop**:
  - Full Docker Compose, local Kubernetes (`kind` / `k3d` / `minikube` with Calico/Cilium for `NetworkPolicy`), Jenkins container, and >= 6 distinct multi-stage non-root images tagged by commit SHA.
