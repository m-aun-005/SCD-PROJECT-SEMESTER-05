# Progress Tracker

Last updated: 2026-12-05. Module-by-module status, submission items and open gaps:
[`project-status.md`](project-status.md).

## Completed
- [x] Phases 0–6 and 9: all backend modules M1 API–M13 (see the README table)
- [x] Phase 7: dataset (360 examples), LoRA runs v1 and v2 on Kaggle, model server, release `scorer-lora-v2`, base vs fine-tuned vs hosted comparison on v2 (`eval/finetune/README.md`)
- [x] Phase 8: React UI with component tests (Taaha Urfan, PR #3)
- [x] Phase 10: Docker images, GitHub Actions, Jenkins, Kubernetes with NetworkPolicy, rollout and rollback on kind (Taaha Urfan)
- [x] Verdict tuning: 30 labelled cases, tuned rules in `config/verdict.yaml` (ADR-0005)
- [x] Validate scouts on demand (M4 via M5) when the knowledge base has too few matching cards (ADR-0006)
- [x] Live end-to-end run of every user story (`scripts/e2e_live.py`, evidence E2E00–E2E09)
- [x] Evidence screenshots: GA01–02, JK01–03, K801, NP01–02, RL01–04, RS01–02, RS04, UI01–06, AO01–03, RT01, FT01

## Remaining
- [ ] Protected `main` and GH01–GH02 screenshots; issues linked to PRs
- [ ] Merge-conflict PR and GH03–GH04 screenshots
- [ ] Native cluster screenshots (Taaha Urfan)
- [ ] `[TO FILL]` notes in the AI-usage log, contribution table, report PDF
