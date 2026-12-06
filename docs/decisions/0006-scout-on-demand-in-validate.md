# ADR-0006: Scout on demand in Validate, after the student approves

- **Title**: When the knowledge base has too few cards about an idea, Validate searches Hacker News and GitHub live, but only after the student approves
- **Status**: Accepted
- **Context**: Project.pdf §3.2 lists Validate step 2 as "retrieve cards; scout on demand" (M6, M4, M5), and M4 must run "scheduled (CronJob) and on demand". Until now the scouts only ran as CronJobs. An idea outside the 2,057 snapshot cards got no new evidence and ended INSUFFICIENT_EVIDENCE, as in the study-group example `docs/evidence/logs/E2E09_*`.
- **Options**:
  1. Never scout during a run; rely on the CronJobs and list this as a known limit.
  2. Always scout during Validate.
  3. Scout only when the evidence is thin, and ask the student first.
- **Decision**: Option 3 (`services/orchestrator/scouting.py`).
  - **Trigger.** After the KB search, M3 counts the distinct retrieved cards that contain at least two of the idea title's keywords. Below `SCOUT_ON_DEMAND_MIN_CARDS` (3, the same as the Evidence gate's `min_sources`), the run pauses with the approval `scout_on_demand`. The pause names the query and the page cost.
  - **Approve.** The Hacker News scout (relevance search) and the GitHub scout query the first three keywords, retrying with two if fewer than three records come back. That is at most 4 pages. Every fetch goes through M5 with the run id, so M5's per-run page cap applies and the pages are charged to the run. Records that do not contain two keywords are dropped as off-topic. The rest go through M6i (dedupe, chunk) into the KB, and Validate searches again.
  - **Decline.** The run continues with the evidence it has. Every other declined approval stops the run, but this step only adds evidence.
  - **Not used for:** Discover ideas (they bring their own gap evidence), re-score runs after a what-if, the behaviour harness and tests (`SCOUT_ON_DEMAND_ENABLED=false`, or a fake M5).
- **Why**: Option 2 would slow every run and fill the KB with loose matches. Option 3 searches only when the verdict would otherwise lack evidence. The student sees what will be fetched and keeps control (U4). One failed source (for example a GitHub 429) is recorded and the run goes on with the other.
- **Cost**:
  - **Coarse relevance.** Keyword matching on the title is simple: a long title can let loosely related stories through, and a title with unusual words can find nothing.
  - **Niches go stale.** New cards go straight into the KB, but niches and trends refresh only on the next scheduled ingestion. Those runs call `post_ingestion_report`.
  - **GitHub rate limit.** Without `GITHUB_TOKEN`, GitHub allows 10 searches per minute.
- **AI use**:
  - The AI assistant designed and implemented the step, the tests (offline with a fake M5) and the UI text for the approval.
  - A live check against the real APIs showed off-topic Hacker News results. That led to the keyword filter before ingestion.
  - We reviewed the trigger rule and the decline behaviour.
