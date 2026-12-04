# Progress Tracker

Last updated: 2026-12-01

## Completed
- [x] Read `Project.pdf` (6 pages) and `Project_Guide.pdf` (8 pages) completely
- [x] Created architecture, requirements matrix, roadmap, ADRs `0001`–`0003`, progress tracker, AI-usage log
- [x] Stage 1–4: FastAPI Gateway (`M1`), 16-table SQLAlchemy + Alembic (`M2`), Auth/Profile/Ideas/Runs/SSE/Metrics, Deterministic Verdict Engine (`M11`)
- [x] Stage 5–6: `M5` Tool Layer, `M4` Scouts (HN, GitHub, YC Directory, Reddit, Product Hunt), `M6i` Ingestion (**2,023 real cards, 4,457 chunks across 3 sources**), `M6` Hybrid RAG + 20-query eval gate, `M7` Niche/Trend Analyst (**376 niches, 48 gaps**)
- [x] Stage 7: Central LLM provider + `ReplayLLMClient`, `M12` Critic & Guardrails (`/check`), `M9` 4-way parallel scorers, `M8` 3-round ideation debate, `M3` Orchestrator + JSONL tracing, offline record/replay behavior tests
- [x] Stage 8: `M10` Scoring Model (`/score`, `/health`, `/ready`, schema retry + hosted fallback, Dockerfile) & `M10t` Fine-Tuning pipeline + Kaggle GPU guide
- [x] Stage 10: `M13` AgenticOps (`/trace`, `/runs/{id}/trace`, `/drift`, `/dashboard`, `/metrics`, offline `replay.py`, Dockerfile) & Verdict Tuning (`eval/verdict/labelled_ideas.json`, `tune_and_eval.py` before/after confusion matrix)

- [x] Backend completion (2026-12-02): runs execute in the background and resume after answers/approvals (`services/orchestrator/executor.py`); Discover wired end to end with ranked results; live SSE progress; Validate now has the Challenge step (Skeptic + Critic), Risk/Duplicate gate inputs (`services/orchestrator/gates.py`) and result-changing clarifying questions; `/challenge` uses the critic against real KB evidence; applying a what-if re-scores version N+1; gateway rate limits; per-run caps on cost, tokens, steps and pages; prompt registry (`prompts/registry.yaml`) recorded on every verdict; `SERVICE_MODE=http` clients for M6/M7/M11/M12/M13 and an M3 service (`POST /execute/{run_id}`); M9 -> M10 scoring path, M10 model server (`services/model_server/`), GGUF export (`jobs/finetune/export_gguf.py`) and 3-way comparison (`jobs/finetune/evaluate_models.py`); behaviour eval harness (`eval/behaviour/`) and nightly eval vs baseline (`eval/run_nightly.py`)

## Remaining
- [ ] Stage 9: Frontend (`M1 UI` — React + TypeScript + Vite + Tailwind)
- [ ] Stage 11: Kubernetes (`k8s/` `idea-validator` + NetworkPolicy), GitHub Actions (`.github/workflows/`), `Jenkinsfile`
- [ ] Run the base vs fine-tuned vs hosted comparison (export GGUF on Kaggle, serve with `services/model_server`, run `jobs/finetune/evaluate_models.py`) and write `eval/finetune/comparison.md`
- [ ] Decide whether to move the tuned thresholds (T_go 73, T_no 52, floor 1.7) into `config/verdict.yaml` (only 12 labelled cases so far; both members should label more)
- [ ] Manual runs: GitHub `main` branch + protection rules, Kaggle GPU LoRA run, 16 GB K8s + Jenkins deployment & screenshots
