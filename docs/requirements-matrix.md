# Requirements Matrix — Idea Generator with Go / No-Go (CS4032)

Mapped directly from `Project.pdf` (Semester Project: Description) and `Project_Guide.pdf` (Semester Project: Setup and Reference Guide).

## 1. User Capabilities (`Project.pdf` Section 2)

| ID | User Capability | Acceptance Criteria ("Done when") | Primary Modules | Status |
|---|---|---|---|---|
| U1 | Sign up, log in, and save profile | Profile stored, editable, changes future recommendations | M1, M2 | Planned (Stage 3) |
| U2 | Discover ideas in a niche or in general | Ranked list of ideas with verdict and short reason | M1, M3, M6, M7, M8, M9-M11 | Planned (Stage 6-7) |
| U3 | Watch agents work live | Screen shows running agent, tool calls, and spend in real time (SSE/WS) | M1, M3, M13 | Planned (Stage 3/7) |
| U4 | Approve or decline expensive deep search | System states cost and pauses before exceeding budget | M1, M3, M12 | Planned (Stage 3/7) |
| U5 | Submit own idea (Validate) & answer clarifying questions | Only questions that change the result are asked; verdict card shown | M1, M3, M9-M11 | Planned (Stage 3/7) |
| U6 | Read a verdict card | Shows verdict, gates, 6 scores + evidence links, weights, confidence, stability | M1, M2, M11 | Planned (Stage 4) |
| U7 | Ask "what would make this GO?" | Concrete changes proposed; applying one computes version 2 via M11 | M1, M2, M11 | Planned (Stage 4) |
| U8 | Press "Challenge" on a claim | Critic re-checks against evidence and defends or removes/adjusts score | M1, M8, M11, M12 | Planned (Stage 4/7) |
| U9 | Compare ideas and see history | Past ideas/versions listed; two ideas compared on all 6 dimensions | M1, M2 | Planned (Stage 3) |
| U10 | See why a verdict is `INSUFFICIENT EVIDENCE` | Card states exactly what was missing and does not guess | M1, M11 | Planned (Stage 4) |

---

## 2. System Modules (`Project.pdf` Section 4 & `Project_Guide.pdf` Section 3)

| Module | Name | Responsibilities | Key Requirements | Status |
|---|---|---|---|---|
| M1 | Web UI and API Gateway | Only external entrance; auth, profile, runs, live progress, history | Runtime API URL, login, rate limits, input validation, UI component tests, `/health`, `/ready`, `/metrics` | In Progress (Backend API first) |
| M2 | Profile, Session and Cache | Postgres persistence + Redis cache | Migrations, layered backend (routes/services/repositories), cache keys include profile & rubric versions, visible cache hits | In Progress (Stage 1-3) |
| M3 | Orchestrator | State-machine supervisor for Discover & Validate | Parallel agents, retries/timeouts, budget stops + approvals, incremental re-run, step tracing | Planned (Stage 7) |
| M4 | Scout Agents | Collect data from >= 3 sources | Scheduled (CronJob) & on-demand, per-source rate limits, failures handled, internet only via M5 | Planned (Stage 5) |
| M5 | Tool Layer | Single controlled internet exit | `POST /fetch`, domain allow-list, rate limits, `robots.txt`, cache, prompt-injection sanitizer, K8s NetworkPolicy | Planned (Stage 5) |
| M6 | Knowledge Base (RAG) | Searchable idea cards & evidence chunks | `POST /search`, hybrid search + rerank, filters (date/source/niche), `card_id#chunk` citations, freshness/coverage, >=20 eval queries | Planned (Stage 5-6) |
| M6i | Ingestion Jobs | Turn fetched pages into indexed idea cards | Dedupe, chunk, embed, index; repeatable; >= 1,500 cards across >= 3 sources | Planned (Stage 5) |
| M7 | Niche and Trend Analyst | Cluster cards into niches & compute trends | Named niches, monthly time series (`niche_stats`), emerging/flat/saturated niches, gap list | Planned (Stage 6) |
| M8 | Idea Generator Agents | Ideator, Gap Analyst, Skeptic debate | Up to 3 debate rounds, cite gap evidence, Skeptic-defeated ideas dropped | Planned (Stage 7) |
| M9 | Validation Agents | 4 parallel scorers covering 6 dimensions | Own rubrics/schemas, computed features + model judgment, must cite `evidence_ids` or abstain | Planned (Stage 7) |
| M10 | Scoring Model | Fine-tuned 1B-3B LLM (LoRA/QLoRA) in own container | `POST /score`, `/health`, `/ready`, schema validation + retry + fallback to hosted LLM | Planned (Stage 7/FT) |
| M10t | Fine-tuning Pipeline | Offline dataset, training & evaluation | >=300 examples (>=60 hand-checked), split by idea, PEFT/TRL or Unsloth on cloud GPU, base vs FT vs hosted table | Planned (FT Stage) |
| M11 | Verdict Engine | Deterministic rules engine (NO LLM) | `POST /verdict`, `POST /whatif`, 4 hard gates, goal weights, thresholds, confidence, sensitivity, challenge, what-if, ConfigMap rules | In Progress (Stage 4) |
| M12 | Critic and Guardrails | Claim verification & safety rails | `POST /check`, claim vs evidence verification, prompt injection defense, input rail, approval gate | Planned (Stage 7) |
| M13 | AgenticOps | Tracing, budgets, registry, evals, drift, metrics | `POST /trace`, `GET /runs/{id}/trace`, replay command, prompt/rubric registry, eval harness, drift reports, `/metrics` | Planned (Stage 3/9) |
| M14 | Platform (Git, CI/CD, K8s) | Repo workflow, GitHub Actions, Jenkins, Docker, K8s | Protected `main`, PR checks, SHA-tagged non-root multi-stage images (>=6), Jenkinsfile, K8s `idea-validator` namespace + NetworkPolicy | In Progress (ongoing) |

---

## 3. Data Entities (`Project_Guide.pdf` Section 2)

| Store | Entity | Key Fields | Status |
|---|---|---|---|
| Postgres (M2) | `users` | `id`, `email`, `password_hash`, `created_at` | In Progress (Stage 2) |
| Postgres (M2) | `profiles` | `user_id`, `skills`, `hours_per_week`, `weeks_available`, `team_size`, `compute`, `goal`, `interests`, `version` | In Progress (Stage 2) |
| Postgres (M2) | `ideas` | `id`, `user_id`, `title`, `source` (`own`/`generated`), `created_at` | In Progress (Stage 2) |
| Postgres (M2) | `idea_versions` | `id`, `idea_id`, `version`, `text`, `structured_data`, `created_at` | In Progress (Stage 2) |
| Postgres (M2) | `verdicts` | `id`, `version_id`, `run_id`, `verdict`, `stability`, `score`, `confidence`, `gates`, `weights`, `thresholds`, `what_would_make_go`, `sensitivity`, `versions`, `created_at` | In Progress (Stage 2) |
| Postgres (M2) | `dimension_scores` | `id`, `verdict_id`, `dimension`, `score`, `confidence`, `evidence_ids`, `features`, `reason`, `rubric_version`, `model` | In Progress (Stage 2) |
| Postgres (M2) | `runs` | `id`, `user_id`, `idea_id`, `workflow_type` (`discover`/`validate`), `status`, `current_step`, `budget`, `cost_usd`, `created_at`, `updated_at` | In Progress (Stage 2) |
| Postgres (M2) | `approvals` | `id`, `run_id`, `action`, `estimated_cost_usd`, `decision`, `decided_at` | In Progress (Stage 2) |
| Postgres (M2) | `traces_index` | `run_id`, `cost_usd`, `latency_ms`, `status`, `steps_count`, `created_at` | In Progress (Stage 2) |
| Postgres (M2) | `conversations` | `id`, `idea_id`, `run_id`, `turns` | In Progress (Stage 2) |
| Postgres (M6/M7) | `cards` | `id`, `name`, `summary`, `problem`, `customer`, `niche_tags`, `stage`, `funding_usd`, `source`, `url`, `published_at`, `fetched_at`, `text` | In Progress (Stage 2) |
| Postgres (M6) | `card_sources` | `id`, `card_id`, `platform`, `url`, `fetched_at` | In Progress (Stage 2) |
| Postgres (M6) | `evidence_chunks` | `id` (`card_id#cN`), `card_id`, `chunk_index`, `text`, `published_at` | In Progress (Stage 2) |
| Postgres (M7) | `niches` | `id`, `name`, `size`, `trend_slope`, `status` | In Progress (Stage 2) |
| Postgres (M7) | `niche_stats` | `id`, `niche_id`, `month`, `launches`, `mentions` | In Progress (Stage 2) |
| Postgres (M6i) | `ingestion_runs` | `id`, `source`, `status`, `added`, `dropped`, `started_at`, `finished_at` | In Progress (Stage 2) |
| Redis | Cache entries | Cached verdicts & retrieval results with TTL, keyed by profile & rubric versions | Planned (Stage 3/6) |
| Qdrant | Vector store | `chunk_id`, `card_id`, `embedding`, `date`, `source`, `niche_tags` | Planned (Stage 5/6) |
| Volumes / Git | `traces/*.jsonl`, `prompts/`, `rubrics/`, `eval/results/*.json` | File-backed traces, versioned prompts/rubrics, evaluation artifacts | Planned (Stage 4/7/9) |

---

## 4. Non-Functional & Platform Deliverables (`Project.pdf` §6, `Project_Guide.pdf` §4-12)

- **Environment portability**: Lightweight Docker Compose profiles for 8 GB WSL2 laptop; full K8s (`idea-validator` namespace) + Jenkins on 16 GB deployment machine. No hardcoded `localhost` in containers.
- **Git & Collaboration**: Feature branches, PRs, protected `main`, conventional commits, intentional merge conflict resolved in PR (with screenshot), AI-usage log, >= 3 design decision records (`docs/decisions/`), signed contribution table.
- **CI/CD**: GitHub Actions (`ruff`, `mypy`, `pytest` including verdict tests & retrieval quality gate, UI component tests, Docker build + Trivy scan, K8s manifest validation); Jenkins (`Build` SHA tag, `Push`, `Deploy`, `Smoke`, nightly `Eval` + baseline comparison + rollback).
- **Verdict Tuning**: Hand-labelled validation set (never used for M10 training), confusion matrices before & after tuning `T_go`, `T_no`, `floor`, `weights` (reporting GO-on-NO-GO errors separately).
