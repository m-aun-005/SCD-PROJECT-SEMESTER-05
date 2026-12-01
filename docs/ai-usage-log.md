# AI-Usage Log

Template from `Project_Guide.pdf` Section 11.2. Every AI-assisted change is recorded with what was asked, what was reviewed/changed, and why.

| Date | Tool | What you asked for | What you changed | Why |
|---|---|---|---|---|
| 2026-12-01 | Antigravity AI | Study `Project.pdf` & `Project_Guide.pdf` and create requirements matrix, architecture, and roadmap docs | Reviewed all 14 modules, scoring math, and DB entities against both PDFs; documented explicit assumptions for feasibility hours and duplicate gate | Establish accurate specification baseline before backend coding |
| 2026-12-01 | Antigravity AI | Build Backend Foundation (M1/M2), 16-table Alembic schema, and M11 Deterministic Verdict Engine | Implemented layered routes/services/repos, fixed SQLAlchemy identity-map stale relationship refresh on `get_latest_version`, used `extend-exclude` in `pyproject.toml`, and verified M11 against Section 5.4 worked example | Deliver tested, type-checked backend core without local LLM dependencies |
