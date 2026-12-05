# Project status against the specification

Checked on 2026-12-05 (updated the same day after the gap fixes) against `Project.pdf` §4 (module "done when" rules) and §6 (submission), and
`Project_Guide.pdf` §4 (Git and platform). Owners: **MA** = Muhammad Aoun (backend, repo owner),
**TU** = Taaha Urfan (UI and platform; M2, M3 and M7 pair-programmed with MA).

## 1. Modules

| Module | Status | What shows it | Open points |
|---|---|---|---|
| M1 API gateway (MA) | Done | Auth, profile, runs, SSE, approvals, compare, `/evidence/sources`, rate limits, `/health` `/ready` `/metrics`; tests in `tests/test_gateway_api.py` | – |
| M1 Web UI (TU) | Done | `services/ui/` (13 component tests), screenshots UI01–UI06; Chat screen with saved conversations (`Chat.tsx`, `tests/test_conversations.py`) | Chat checked in headless Chrome (desktop and phone width) with the real model on 2026-12-05; no report screenshot yet; TU review pending |
| M2 persistence and cache (MA, TU) | Done | 16 tables with Alembic, Redis cache of verdicts and retrieval results, keyed by profile, rubric and knowledge-base versions | Checked against `redis:7-alpine` in Docker on 2026-12-05 |
| M3 orchestrator (MA, TU) | Done | Discover and Validate state machines, budgets and approvals, resumable runs, re-score on what-if, traces; Validate scouts on demand when the KB has too few matching cards (ADR-0006) | – |
| M4 scouts (MA) | Done | HN, GitHub, YC directory, Reddit, Product Hunt; CronJobs in `k8s/05-scout-cronjobs.yaml`; on demand from Validate after approval (`services/orchestrator/scouting.py`); drift report after ingestion (`AO03_drift-after-ingestion.txt`) | – |
| M5 tool layer (MA) | Done | `/fetch` with allow-list, robots.txt, rate limits, cache, sanitizer, per-run page budget; NetworkPolicy evidence NP01/NP02 | – |
| M6 knowledge base (MA) | Done | Hybrid search with rerank, filters, `card_id#cN` citations, Qdrant vector store with in-process fallback, retrieval gate (RT01: recall@5 1.0, MRR 0.94 on 20 queries) | The 20 benchmark queries use a 13-chunk corpus, not the full KB; say so in the report. Qdrant filled (4,524 vectors) and searched with `qdrant:v1.12.1` in Docker on 2026-12-05 |
| M6i ingestion (MA) | Done | 2,057 cards (GitHub 575, HN 732, YC 750) in `jobs/ingestion/snapshot/` | – |
| M7 analyst (MA, TU) | Done | Named niches, monthly `niche_stats`, rising / flat / saturated, gap list | – |
| M8 idea agents (MA) | Done | Ideator, Gap Analyst and Skeptic debate (up to 3 rounds), ideas cite gap evidence, Discover constraints reach the prompts; own container. Open: in one live run with constraints the Skeptic dropped both ideas, in one without it kept both; retest | Many Discover ideas end INSUFFICIENT_EVIDENCE because the KB has little evidence for new ideas (known limit) |
| M9 scorers (MA) | Done | 4 parallel scorers, own rubrics, cite evidence ids or abstain; own container; what-if re-runs only the changed scorer | – |
| M10 scoring model (MA) | Done | `scorer-lora-v2` release, model server, schema retry, hosted fallback | – |
| M10t fine-tuning (MA) | Done | 360 examples (295 train, 65 test), Kaggle LoRA run v2; comparison in `eval/finetune/` (MAE fine-tuned 0.885, hosted 1.871, base 3.750) and FT01 | Train alone is 295: the spec's "at least 300 training examples" is met only if all 360 count |
| M11 verdict engine (MA) | Done | Gates, weights, thresholds, confidence, sensitivity, what-if; tuned rules in `config/verdict.yaml` (ADR-0005; tune 95.8%, holdout 83.3%, no GO on a NO-GO) | – |
| M12 critic and guardrails (MA) | Done | `/check`, claim vs evidence, injection defence, approval gate; challenge flow E2E04 | – |
| M13 AgenticOps (MA) | Done | Traces, replay, prompt and rubric registry, eval harness, drift, dashboard and `/metrics`, HTML pages; AO01–AO03 | – |
| M14 platform (TU) | Verified on kind and WSL 2 Minikube | 14 Dockerfiles, GitHub Actions, Jenkinsfile, `k8s/` with NetworkPolicy, rollout and rollback, HPA, requests and limits from measurements | The Jenkins delivery evidence uses kind. The native cluster screenshots and additional HTTP load measurements use Minikube. These runs predate the `ideation`, `validators`, Qdrant and model-proxy changes. On 2026-12-05 a reduced Minikube deployment of the new code (one replica each, stand-in model, no model_server, Ingress or HPA) passed all flows, `smoke_test.sh`, the NetworkPolicy test and a scout job; the full deployment is not yet re-verified |

## 2. Phases (`docs/development-roadmap.md`)

| Phase | Status |
|---|---|
| 0 Study and docs | Done |
| 1 Backend foundation | Done |
| 2 Data, auth and APIs | Done |
| 3 Verdict engine | Done |
| 4 Knowledge base and collection | Done |
| 5 RAG and niche analysis | Done |
| 6 Multi-agent system | Done |
| 7 Fine-tuning | Done |
| 8 Frontend | Done (TU) |
| 9 AgenticOps and verdict tuning | Done |
| 10 Docker, Kubernetes and CI/CD | Done (TU). Jenkins delivery on kind and native cluster checks on WSL 2 Minikube |
| Live end-to-end validation | Done: `scripts/e2e_live.py`, evidence `docs/evidence/logs/E2E00`–`E2E09` |

## 3. Submission items (`Project.pdf` §6)

| Item | Status |
|---|---|
| Repository with a README that lets someone start the system | Done (README rewritten 2026-12-05) |
| Report PDF (at most 10 pages) | [Report](../output/pdf/CS4032-Idea-Validator-Report.pdf): plain black-and-white layout with a title page and contents, a 10-page body (pages 3–12) covering every §6.2 section, and Appendix A with all screenshots and captions, including the backend screenshots in A.5 (36 pages in all). Source `docs/report/report.html`, rebuilt with `scripts/build_report.sh`. It replaces the five-page version released in PR #10 (source `submission-report.html`) |
| Screenshot: protected `main` and a PR with required checks | GH01 shows the active ruleset and GH02 shows [PR #2 checks](https://github.com/m-aun-005/SCD-PROJECT-SEMESTER-05/pull/2/checks) |
| Screenshot: merge-conflict PR | GH03 records the conflict for [PR #5](https://github.com/m-aun-005/SCD-PROJECT-SEMESTER-05/pull/5) (approved and merged). GH04 shows the resolution commit |
| Screenshots: green and failing GitHub Actions run | Done (GA01, GA02) |
| Screenshots: green and failing Jenkins run | Done (JK01, JK02) |
| Screenshots: all pods, rollout and rollback, NetworkPolicy test | Native WSL terminal captures K801, RL01–RL04, and NP01–NP02 from Minikube. RS01–RS04 cover resource and autoscaler evidence |
| Screenshots: interface (6 views) | Done (UI01–UI06) |
| Screenshots: trace, dashboard, drift report | Done (AO01–AO03) |
| Screenshots: retrieval result, fine-tuning comparison | Done (RT01; FT01 shows the v2 comparison, the archived v1 run is `FT01_finetuning-v1-comparison.png`) |
| Extra backend screenshots | VT01 verdict tuning, TS01 tests and behaviour harness, LV01 second live run, FT02a–e Kaggle fine-tuning run, FT03 v2 training log, GH05 release PR #1 checks |
| AI-usage log | Present. Kept as it is by team decision; four `[TO FILL]` notes and some "review pending" rows remain |
| At least 3 design decision records | Done (7 ADRs) |
| Signed contribution table matching git history | Done: PRs and reviews recorded, hours (MA 21, TU 18) and signatures (M.A., T.U.) entered |

## 4. Gaps, by owner

**MA**
- Report: rebuild it with `scripts/build_report.sh` if any figure changes (for example a new GH02
  after the next release PR), and both members read it once before submission. Agree with TU
  whether to remove the older source `docs/submission-report.html`.
- Open the second release PR from `dev` to `main`. The first one, PR #10, closed issues #7 and #8.

- The report and submission bundle describe the system before the 2026-12-05 gap fixes (image, CI
  check and test counts, module layout). Decide whether to rebuild them.

**Both**
- Submit the repository and report through GCR.
