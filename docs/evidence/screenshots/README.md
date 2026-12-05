# Interface captures

UI02 shows the live Discover results in the VS Code browser with the full run URL visible. UI01 and UI03–UI06 show the local student workflow in Chrome with the address bar visible. UI05 shows the What-if comparison at version 2.

GA01 and GA02 are GitHub Actions viewport captures. JK01 shows the successful Docker Hub delivery run. JK02 shows the deliberately invalid image build, which stopped before deployment. JK03 shows a separate timer-triggered delivery run and evaluation. [Actions runs](../logs/GitHub-Actions.md) · [Docker Hub delivery runs](../logs/JK_dockerhub-delivery.txt) · [Local failure verification](../logs/Jenkins_kind-verification.txt)

K801, NP01–NP02, RL01–RL04, RS01–RS02, and RS04 reproduce the recorded command output. Each image names its source file in [the evidence logs](../logs/). Native terminal screenshots for these checks are still pending.

## AgenticOps, retrieval and fine-tuning (Muhammad Aoun)

Captured with headless Chrome from the running M13 service (`uvicorn services.agentops.app:app --port 8009`, local database and `traces/` of the live runs in `../logs/E2E00_summary.md`).

- **AO01_trace** — `/runs/run_31c231fa78fb/trace/page`: the 14 trace steps of the live Validate run (input rail, retrieval, gates, clarifying question, resume, four scorers on `openai/gpt-oss-120b`, Skeptic, critic, verdict engine), with tokens, cost and latency per step.
- **AO02_dashboard** — `/dashboard/page`: cost per verdict, latency per agent, cache hit rate, fallbacks, approvals, blocked injections, verdict distribution, drift and recent runs.
- **AO03_drift-report** — `/drift/page` after the scout ingestion in `../logs/AO03_drift-after-ingestion.txt` (30 new Hacker News cards): freshness, niche coverage and the verdict-distribution shift. The alert is raised because most verdicts so far come from the day's test runs.
- **FT01_finetune-comparison** — rendering of `../../../eval/finetune/comparison.json`: on the 65 hand-checked test rows the fine-tuned `scorer-lora@v2` has MAE 0.885 against 3.750 for the base and 1.871 for the hosted model, with 100% valid JSON and real evidence ids; the v1 run is shown below it.
- **RT01_retrieval-result** — rendering of `../logs/RT01_retrieval-result.txt`: recall@5 1.0 and MRR 0.94 on the 20 hand-written queries, plus the CI retrieval gate.
