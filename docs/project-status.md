# Project status against the specification

Checked on 2026-12-05 against `Project.pdf` §4 (module "done when" rules) and §6 (submission), and
`Project_Guide.pdf` §4 (Git and platform). Owners: **MA** = Muhammad Aoun (backend, repo owner),
**TU** = Taaha Urfan (UI and platform).

## 1. Modules

| Module | Status | What shows it | Open points |
|---|---|---|---|
| M1 API gateway (MA) | Done | Auth, profile, runs, SSE, approvals, compare, `/evidence/sources`, rate limits, `/health` `/ready` `/metrics`; tests in `tests/test_gateway_api.py` | – |
| M1 Web UI (TU) | Done | `services/ui/` (7 component tests), screenshots UI01–UI06 | – |
| M2 persistence and cache (MA) | Done | 16 tables with Alembic, Redis cache keyed by profile and rubric versions | – |
| M3 orchestrator (MA) | Done, one gap | Discover and Validate state machines, budgets and approvals, resumable runs, re-score on what-if, traces | Validate step 2 "scout on demand" is not wired: Validate only reads the KB (see §4) |
| M4 scouts (MA) | Done, one gap | HN, GitHub, YC directory, Reddit, Product Hunt; CronJobs in `k8s/05-scout-cronjobs.yaml`; drift report after ingestion (`AO03_drift-after-ingestion.txt`) | On-demand scouting from Validate (same gap as M3) |
| M5 tool layer (MA) | Done | `/fetch` with allow-list, robots.txt, rate limits, cache, sanitizer, per-run page budget; NetworkPolicy evidence NP01/NP02 | – |
| M6 knowledge base (MA) | Done | Hybrid search with rerank, filters, `card_id#cN` citations, retrieval gate (RT01: recall@5 1.0, MRR 0.94 on 20 queries) | The 20 benchmark queries use a 13-chunk corpus, not the full KB; say so in the report |
| M6i ingestion (MA) | Done | 2,057 cards (GitHub 575, HN 732, YC 750) in `jobs/ingestion/snapshot/` | – |
| M7 analyst (MA) | Done | Named niches, monthly `niche_stats`, emerging / flat / saturated, gap list | – |
| M8 idea agents (MA) | Done | Ideator, Gap Analyst and Skeptic debate (up to 3 rounds), ideas cite gap evidence | Many Discover ideas end INSUFFICIENT_EVIDENCE because the KB has little evidence for new ideas (known limit) |
| M9 scorers (MA) | Done | 4 parallel scorers, own rubrics, cite evidence ids or abstain | – |
| M10 scoring model (MA) | Done | `scorer-lora-v2` release, model server, schema retry, hosted fallback | – |
| M10t fine-tuning (MA) | Nearly done | 360 examples (295 train, 65 test), Kaggle LoRA run v2, `jobs/finetune/evaluate_models.py` | Base vs fine-tuned comparison on v2 is running; hosted column waits for the Groq daily quota. Train alone is 295: the spec's "at least 300 training examples" is met only if all 360 count |
| M11 verdict engine (MA) | Done | Gates, weights, thresholds, confidence, sensitivity, what-if; tuned rules in `config/verdict.yaml` (ADR-0005; tune 95.8%, holdout 83.3%, no GO on a NO-GO) | – |
| M12 critic and guardrails (MA) | Done | `/check`, claim vs evidence, injection defence, approval gate; challenge flow E2E04 | – |
| M13 AgenticOps (MA) | Done | Traces, replay, prompt and rubric registry, eval harness, drift, dashboard and `/metrics`, HTML pages; AO01–AO03 | – |
| M14 platform (TU) | Done on kind | 12 Dockerfiles, GitHub Actions, Jenkinsfile, `k8s/` with NetworkPolicy, rollout and rollback, HPA, requests and limits from measurements | Several cluster screenshots are rendered from logs; native screenshots from a re-run are pending. Guide §4.3 allows kind, minikube or k3d |

## 2. Phases (`docs/development-roadmap.md`)

| Phase | Status |
|---|---|
| 0 Study and docs | Done |
| 1 Backend foundation | Done |
| 2 Data, auth and APIs | Done |
| 3 Verdict engine | Done |
| 4 Knowledge base and collection | Done (on-demand scouting open) |
| 5 RAG and niche analysis | Done |
| 6 Multi-agent system | Done |
| 7 Fine-tuning | Comparison table being regenerated for v2 |
| 8 Frontend | Done (TU) |
| 9 AgenticOps and verdict tuning | Done |
| 10 Docker, Kubernetes and CI/CD | Done on kind (TU); native screenshots pending |
| Live end-to-end validation | Done: `scripts/e2e_live.py`, evidence `docs/evidence/logs/E2E00`–`E2E09` |

## 3. Submission items (`Project.pdf` §6)

| Item | Status |
|---|---|
| Repository with a README that lets someone start the system | Done (README rewritten 2026-12-05) |
| Report PDF (at most 10 pages) | Not started. `docs/member-2-report-sections.md` has TU's platform sections |
| Screenshot: protected `main` and a PR with required checks | **Missing.** Needs a logged-in GitHub page (MA) |
| Screenshot: merge-conflict PR | **Missing.** No conflict PR exists yet (both members) |
| Screenshots: green and failing GitHub Actions run | Done (GA01, GA02) |
| Screenshots: green and failing Jenkins run | Done (JK01, JK02) |
| Screenshots: all pods, rollout and rollback, NetworkPolicy test | Present (K801, RL01–RL04, NP01–NP02), rendered from logs; native ones pending (TU) |
| Screenshots: interface (6 views) | Done (UI01–UI06) |
| Screenshots: trace, dashboard, drift report | Done (AO01–AO03) |
| Screenshots: retrieval result, fine-tuning comparison | RT01 done; FT01 after the comparison finishes |
| AI-usage log | Present. Four `[TO FILL]` notes and TU's "review pending" rows still need the members' own words |
| At least 3 design decision records | Done (5 ADRs) |
| Signed contribution table matching git history | Hours, PR counts and signatures are `[TBD]` |

## 4. Gaps, by owner

**MA**
- Protect `main` (pull requests only, required checks, one review), then screenshot the settings
  page and a PR into `main` with the checks (GH01, GH02). PR #1 was merged without a review.
- Guide §4.2 asks for one issue per task linked to its PR. The repository has no issues yet.
- Decide whether to add on-demand scouting to Validate (M3 step 2, M4 "on demand"), or list it as a
  known limit in the report.
- Fill the four `[TO FILL]` notes in `docs/ai-usage-log.md` and the contribution table.
- Write the report PDF.

**TU**
- Re-run the cluster (minikube or kind) and take native screenshots of pods, rollout and rollback,
  and the NetworkPolicy test.
- Finish the "review pending" notes on his AI-usage rows.

**Both**
- Create the merge conflict on purpose (two branches edit the same lines), resolve it in a PR and
  take the screenshot (GH03, GH04).
- Review each other's PRs (PR #3 has no review record) and sign the contribution table.
