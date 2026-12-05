# Submission screenshots

## Student interface

| Capture | Caption |
|---|---|
| [UI01](UI01_profile.png) | Student profile and saved preferences in the browser. |
| [UI02](UI02_discover-results.png) | Five ranked ideas from the live Discover run. |
| [UI03](UI03_verdict-card.png) | Verdict card for the CI log triage idea. |
| [UI04](UI04_challenge.png) | The challenge removes an unsupported competition claim. |
| [UI05](UI05_what-if-v2.png) | The What-if change produces version 2 for comparison. |
| [UI06](UI06_insufficient-evidence.png) | The verdict explains the insufficient-evidence outcome. |

## Git, CI, and delivery

| Capture | Caption |
|---|---|
| [GH01](GH01_protected-main.png) | The active GitHub ruleset requires PR approval and passing checks on the default branch. |
| [GH02](GH02_required-checks.png) | PR #2 merged into `main` with 13 passing checks. |
| [GH03](GH03_merge-conflict.png) | GitHub reports PR #5 as conflicting and Git reproduces the add/add conflict in the WSL terminal. |
| [GH04](GH04_conflict-resolved.png) | PR #5 lists the commit that preserved both rollout instructions and resolved the conflict. |
| [GA01](GA01_actions-green-run.png) | GitHub Actions passes the PR workflow. |
| [GA02](GA02_actions-failing-run.png) | GitHub Actions records a failed run. |
| [JK01](JK01_jenkins-green-run.png) | Jenkins builds and pushes the Docker Hub images, deploys, and smoke-tests. |
| [JK02](JK02_jenkins-failing-run.png) | An invalid image build stops Jenkins before deployment. |
| [JK03](JK03_jenkins-nightly-eval.png) | The timer starts a Jenkins delivery and nightly evaluation. |

[GitHub Actions runs](../logs/GitHub-Actions.md) · [Jenkins delivery runs](../logs/JK_dockerhub-delivery.txt) · [Jenkins failure verification](../logs/Jenkins_kind-verification.txt)

## Kubernetes

K801, NP01–NP02, RL01–RL04, RS01–RS02, and RS04 were captured from live Ubuntu terminal sessions on the WSL 2 Minikube cluster. [Minikube commands and results](../logs/minikube-wsl/README.md) · [Earlier kind evidence](../logs/)

| Capture | Caption |
|---|---|
| [K801](K801_all-pods-running.png) | Pod readiness and completed setup jobs in the application namespace. |
| [NP01](NP01_networkpolicy-test.png) | The gateway is blocked by egress policy while the tools workload reaches the public test endpoint. |
| [NP02](NP02_networkpolicies.png) | The egress policies applied to the application namespace. |
| [RL01](RL01_rollout.png) | Kubernetes rolls out the working UI release. |
| [RL02](RL02_bad-release.png) | The invalid image fails to pull while the working replica remains available. |
| [RL03](RL03_rollback.png) | Kubernetes undoes the bad release and returns the UI to ready. |
| [RL04](RL04_rollout-history.png) | Deployment history after the rollout and rollback. |
| [RS01](RS01_top-idle.png) | Pod CPU and memory at idle. |
| [RS02](RS02_top-under-load.png) | Pod CPU and memory during the HTTP load test. |
| [RS04](RS04_hpa.png) | The gateway autoscaler records the increase from two to five replicas. |

## AgenticOps and evaluation

| Capture | Caption |
|---|---|
| [AO01](AO01_trace.png) | AgenticOps trace for a live Validate run. |
| [AO02](AO02_dashboard.png) | Verdict distribution, costs and cache metrics on the AgenticOps dashboard. |
| [AO03](AO03_drift-report.png) | Drift and freshness report after ingestion. |
| [RT01](RT01_retrieval-result.png) | Retrieval regression benchmark results. |
| [FT01](FT01_finetune-comparison.png) | Base, fine-tuned (scorer-lora@v2) and hosted models on the 65 test rows: fine-tuned MAE 0.885, hosted 1.871, base 3.750. |
| [FT01 v1](FT01_finetuning-v1-comparison.png) | Archived three-way comparison for the v1 adapter, base model, and hosted model. |

## AgenticOps, retrieval and fine-tuning (Muhammad Aoun)

Captured with headless Chrome from the running M13 service (`uvicorn services.agentops.app:app --port 8009`, local database and `traces/` of the live runs in `../logs/E2E00_summary.md`).

- **AO01_trace** — `/runs/run_31c231fa78fb/trace/page`: the 14 trace steps of the live Validate run (input rail, retrieval, gates, clarifying question, resume, four scorers on `openai/gpt-oss-120b`, Skeptic, critic, verdict engine), with tokens, cost and latency per step.
- **AO02_dashboard** — `/dashboard/page`: cost per verdict, latency per agent, cache hit rate, fallbacks, approvals, blocked injections, verdict distribution, drift and recent runs.
- **AO03_drift-report** — `/drift/page` after the scout ingestion in `../logs/AO03_drift-after-ingestion.txt` (30 new Hacker News cards): freshness, niche coverage and the verdict-distribution shift. The alert is raised because most verdicts so far come from the day's test runs.
- **FT01_finetune-comparison** — rendering of `../../../eval/finetune/comparison.json`: on the 65 hand-checked test rows the fine-tuned `scorer-lora@v2` has MAE 0.885 against 3.750 for the base and 1.871 for the hosted model, with 100% valid JSON and real evidence ids; the v1 run is shown below it.
- **RT01_retrieval-result** — rendering of `../logs/RT01_retrieval-result.txt`: recall@5 1.0 and MRR 0.94 on the 20 hand-written queries, plus the CI retrieval gate.

## Backend runs and evaluation (Muhammad Aoun)

Screenshots of the WSL terminal on 2026-12-05 and of the Kaggle notebook on 2026-12-01.

| Capture | Caption |
|---|---|
| [VT01](VT01_verdict-tuning.png), [VT01b](VT01b_verdict-tuning.png), [VT01c](VT01c_verdict-tuning.png) | `python -m eval.verdict.tune_and_eval --out-dir eval/verdict`: before, ADR-0005 rules only, and after. Tune 83.3% to 95.8%, holdout 50.0% to 83.3%, no GO on a NO-GO. The committed `tuning_report.md` did not change. |
| [TS01](TS01_backend-tests.png) | `pytest -q` (78 passed), the retrieval gate and the 6/6 behaviour scenarios. |
| [LV01](LV01_live-e2e-run.png) | Second live run, `python scripts/e2e_live.py --out-dir docs/evidence/logs/live-run-2`: Validate GO, STABLE at 95.0, what-if version 2 at 98.0, Discover with two ranked ideas, compare and the M13 trace. Logs in [`../logs/live-run-2/`](../logs/live-run-2/). |
| [FT02a](FT02a_kaggle-training-start.png)–[FT02e](FT02e_kaggle-adapter-saved.png) | Kaggle fine-tuning run of 2026-12-01: start, the test-set evaluation after each of the 3 epochs (loss 1.258, 1.097, 1.074), and the saved adapter. An earlier run than the v2 results in `eval/finetune/`. |
| [FT03](FT03_training-log-v2.png) | `cat eval/finetune/training_log_v2.md`: the v2 Kaggle run of 2026-12-04 used in the report, test loss 1.438, 1.255, 1.222 after epochs 1 to 3. |
| [GH05](GH05_release-pr-checks.png) | PR #1, the first release from `dev` to `main`: 13 checks passed, no conflicts. |
