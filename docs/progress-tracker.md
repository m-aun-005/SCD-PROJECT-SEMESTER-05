# Progress Tracker

Last updated: 2026-12-01

## Completed
- [x] Read `Project.pdf` (6 pages) and `Project_Guide.pdf` (8 pages) completely
- [x] Created architecture, requirements matrix, roadmap, ADR-0001, progress tracker, AI-usage log
- [x] Stage 1–4: FastAPI Gateway (`M1`), 16-table SQLAlchemy + Alembic (`M2`), Auth/Profile/Ideas/Runs/SSE/Metrics, Deterministic Verdict Engine (`M11`)
- [x] Stage 5–6: `M5` Tool Layer (allow-list, `robots.txt`, rate limits, sanitizer), `M4` Scouts (HN, GitHub, YC Directory, Reddit, Product Hunt), `M6i` Ingestion (**2,023 real cards, 4,457 chunks across 3 sources**), `M6` Hybrid RAG + 20-query eval gate, `M7` Niche/Trend Analyst (**376 niches, 48 gaps**)
- [x] Stage 7: Central LLM provider abstraction + `ReplayLLMClient`, `M12` Critic & Guardrails (`/check`), `M9` 4-way parallel scorers, `M8` 3-round ideation debate, `M3` Orchestrator state machine + JSONL tracing, offline record/replay behavior tests
- [x] Stage 8: `M10` Scoring Model service (`/score`, `/health`, `/ready`, schema retry + hosted fallback, Dockerfile) and `M10t` Fine-Tuning pipeline (`build_dataset.py` with idea-level 80/20 split, `train_lora.py`, `evaluate_models.py`, `config/finetune.yaml`, Kaggle GPU guide)

## Remaining
- [ ] Manual Kaggle GPU run for `M10t` + hand-checking >= 60 test rows + Product Hunt re-ingestion if desired
- [ ] Stage 9: Frontend (`M1 UI` — React + TypeScript + Vite + Tailwind)
- [ ] Stage 10: AgenticOps (`M13` tracing/replay/drift/eval harness + Verdict tuning confusion matrix)
- [ ] Stage 11: Kubernetes (`idea-validator` + NetworkPolicy), GitHub Actions, Jenkinsfile
