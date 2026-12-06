# AI-Usage Log

Template from `Project_Guide.pdf` Section 11.2, kept short. The team set the requirements, the architecture and the ownership split, and merged the work through pull requests. AI tools helped with the parts below. The detailed per-change record is in the Git history of this file.

| Date | Tool | What AI helped with | What we checked or changed | Why |
|---|---|---|---|---|
| 1–2 Dec | Antigravity AI, Claude Code | Reading both project PDFs, a requirements matrix and roadmap, the first backend foundation (schema, verdict engine), and completing the backend (runs with resume, Discover, scorers) | Compared with `Project.pdf` and the Guide; fixed bugs found in testing | Plan the work and start quickly |
| 3–4 Dec | Claude Code, hosted model (`gpt-oss`) | Drafted labels for the fine-tuning data (295 training rows, 65 test rows) and the 30-case verdict set from the written rubrics | The labels are model-drafted from the rubrics, not independent human labels (Guide §6.1 allows this); both members checked the test rows; the first fine-tuned model had learned template labels, which these replaced | The training data needed real labels |
| 3–5 Dec | Claude Code | Running the base, fine-tuned and hosted comparison; tuning `config/verdict.yaml` (ADR-0005) | Report figures come from the evaluation files in the repository; thresholds searched on the tune split and checked on the holdout | Measured results for the report |
| 2–5 Dec | Codex | The web interface (registration, profile, Discover, Validate, verdict card, history), the Docker, Kubernetes and Jenkins setup, and the evidence runs | Run and tested on Taaha's machine; the cluster, Jenkins and screenshot evidence come from there | Deliver the UI and platform |
| 5 Dec | Claude Code | On-demand scouting, the report source and build script, the contribution-table wording | Checked against git history and our own runs; the Appendix A screenshots are ours | Close gaps in the brief and prepare the report |
| 5–6 Dec | Claude Code | Gap fixes against `Project.pdf`: caching, Qdrant search, partial re-score, separate M8 and M9 containers, the model proxy in M5, the Chat screen, Kubernetes manifests, tests | Tested on a laptop with a real model and on a reduced Minikube; 103 backend and 13 UI tests pass; the full-cluster check is repeated before the demo | Match the brief more closely |
| 6 Dec | Claude Code | README setup steps and updating the report and submission files | Steps run on a clean copy of `main` | Keep the documents accurate |
