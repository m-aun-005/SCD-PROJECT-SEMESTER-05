# Live end-to-end run — 2026-12-04 17:06 UTC, commit dd86f6c, API http://localhost:8000

1. Gateway health: {'status': 'ok', 'service': 'gateway'}
2. U1: registered and logged in as e2e-20261204170616@example.com
3. U1: profile saved (goal portfolio, 10.0 h/week)
4. U5: Validate started: run run_bc5fcf3d52e3, idea idea_9bb62f4954e2
  - question (estimated_hours): Approximately how many hours will the MVP take to build? (Your profile has 120 hours available; this decides the Feasibility gate.) -> answered '80'
   finished completed in 36s, cost $0.0042 of $0.5
   U6 verdict: GO (STABLE), score 83.0, confidence 0.8308, gates pass/pass/pass/pass
5. U3: live event stream: 16 step events + final status
6. U8: challenged the feasibility claim -> critic ['defended'], new version: False
7. U7: what-if feasibility +1 -> version 2: GO (STABLE), score 88.0
   re-score run completed: GO (STABLE), score 75.0, confidence 0.7842, gates pass/pass/pass/pass
8. U9: history has 2 version(s) of the idea
9. U2: Discover completed in 114s, cost $0.0028, 2 ranked idea(s)
   #1 EduNotify – Self‑Hosted Omnichannel Notification Hub: INSUFFICIENT_EVIDENCE (STABLE), score 15.0
   #2 DevPulse Dashboard – Unified Productivity & Notification Center: INSUFFICIENT_EVIDENCE (STABLE), score 0.0
10. U9: compared two ideas, dimension differences {'demand_pain': 3.0, 'competition': 3.0, 'differentiation': 0.0, 'feasibility': 4.0, 'risk': 3.0, 'learning': 4.0}
11. M13 trace of the Validate run: 14 steps, agents ['competition_diff_scorer', 'critic', 'demand_pain_scorer', 'feasibility_learning_scorer', 'gate_checker', 'intake', 'kb_retriever', 'risk_scorer', 'skeptic', 'verdict_engine']
    dashboard: 26 verdicts, cost/verdict $0.002552, cache hit rate 0.0229
    drift report saved (baseline_distribution, covered_niches, current_distribution, distribution_shift, drift_alert, freshness_age_days)

## Notes (written after the run)

- Run with `scripts/e2e_live.py` against a local gateway (`SERVICE_MODE=inprocess`, SQLite, knowledge
  base of 2,057 cards) and the hosted model `openai/gpt-oss-120b` on Groq. M13 AgentOps ran as its
  own service on port 8009; `AO01_trace.json`, `AO02_dashboard.json` / `AO02_metrics.txt` and
  `AO03_drift-report.json` come from it. The dashboard counts include the earlier debugging runs of
  the same day.
- Discover (step 9) ran after Groq's free-tier daily limit for gpt-oss-120b (200,000 tokens/day)
  had been reached by the earlier runs, so every scorer call was refused with HTTP 429. The engine
  answered INSUFFICIENT_EVIDENCE for both ideas instead of guessing, which is the intended behaviour
  (see the errors in the Discover trace). An earlier Discover run the same day, after the gap
  evidence fix, scored its second idea NO-GO (43.0) on real evidence.
- `E2E09_*` is a first run on an idea the knowledge base does not cover (a study-group matcher):
  four of six scorers found no relevant evidence and abstained, so the verdict is
  INSUFFICIENT_EVIDENCE (U10).
- What the live runs found and fixed (commit after this file): Discover validated its ideas only
  on a title search and ignored the gap evidence they were built from; a scorer that failed with a
  rate limit (score 0, no evidence) breached the floor and turned a GO into PIVOT; one LLM call
  gave up on 429 after 60 s.
