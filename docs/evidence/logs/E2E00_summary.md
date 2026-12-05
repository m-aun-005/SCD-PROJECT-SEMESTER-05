# Live end-to-end run — 2026-12-05 05:01 UTC, commit d0b4da1, API http://localhost:8000

1. Gateway health: {'status': 'ok', 'service': 'gateway'}
2. U1: registered and logged in as e2e-20261205050149@example.com
3. U1: profile saved (goal portfolio, 10.0 h/week)
4. U5: Validate started: run run_31c231fa78fb, idea idea_035ebfcafdfd
  - question (estimated_hours): Approximately how many hours will the MVP take to build? (Your profile has 120 hours available; this decides the Feasibility gate.) -> answered '80'
   finished completed in 33s, cost $0.0039 of $0.5
   U6 verdict: GO (BORDERLINE), score 83.0, confidence 0.7958, gates pass/pass/pass/pass
5. U3: live event stream: 16 step events + final status
6. U8: challenged the demand_pain claim -> critic ['defended'], new version: False
7. U7: what-if demand_pain +1 -> version 2: GO (STABLE), score 86.0
   re-score run completed: GO (BORDERLINE), score 79.5, confidence 0.825, gates pass/pass/pass/pass
8. U9: history has 2 version(s) of the idea
9. U2: Discover completed in 197s, cost $0.0075, 2 ranked idea(s)
   #1 NotifyLite – Open‑Source Omnichannel Notification Service: INSUFFICIENT_EVIDENCE (STABLE), score 71.0
   #2 DevPulse – Self‑Hosted Productivity & Repo Automation Dashboard: INSUFFICIENT_EVIDENCE (STABLE), score 54.0
10. U9: compared two ideas, dimension differences {'demand_pain': 2.0, 'competition': 1.0, 'differentiation': 2.0, 'feasibility': -0.5, 'risk': -1.0, 'learning': -0.5}
11. M13 trace of the Validate run: 14 steps, agents ['competition_diff_scorer', 'critic', 'demand_pain_scorer', 'feasibility_learning_scorer', 'gate_checker', 'intake', 'kb_retriever', 'risk_scorer', 'skeptic', 'verdict_engine']
    dashboard: 31 verdicts, cost/verdict $0.002629, cache hit rate 0.0229
    drift report saved (baseline_distribution, covered_niches, current_distribution, distribution_shift, drift_alert, freshness_age_days)

## Notes (written after the run)

- Run on commit d0b4da1, which is the same code as e8f8507 on `dev` after rebasing onto the UI work. Run with `scripts/e2e_live.py` against a local gateway (`SERVICE_MODE=inprocess`, SQLite, knowledge
  base of 2,057 cards) and the hosted model `openai/gpt-oss-120b` on Groq, with no failed model
  calls. M13 AgentOps ran as its own service on port 8009 and produced `AO01_trace.json`,
  `AO02_dashboard.json` / `AO02_metrics.txt` and `AO03_drift-report.json`. The dashboard counts
  include the debugging runs of 2026-12-04.
- Discover (step 9): both generated ideas were scored. For each, at least one scorer found no
  evidence in the knowledge base that supported a score (NotifyLite: demand_pain; DevPulse:
  competition, differentiation, risk). The engine therefore answered INSUFFICIENT_EVIDENCE naming
  those dimensions instead of guessing (U10). Retrieval ranking is being improved separately.
- `E2E09_*` is a run on an idea the knowledge base does not cover (a study-group matcher): four of
  six scorers abstained, verdict INSUFFICIENT_EVIDENCE.
- Earlier live runs found three bugs, fixed in commits 6d97a6c, 8e597a5 and 1b8ad03:
  - Discover ignored the gap evidence its ideas were built from.
  - A rate-limited scorer (score 0) breached the floor and turned GO into PIVOT.
  - LLM calls stopped waiting on HTTP 429 after 60 s.
