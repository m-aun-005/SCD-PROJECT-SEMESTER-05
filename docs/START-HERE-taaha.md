# Start Here — Taaha Urfan (Member 2, `T-Urfan`)

You own two parts of the project: the **web interface (M1 UI)** and the **platform (M14)**:
Docker, Kubernetes, Jenkins and the GitHub Actions evidence. The backend (M1 API to M13) is done
and tested; Muhammad Aoun (`m-aun-005`) owns it and reviews your pull requests.

Everything you need is in this repository. You do **not** need any file from Muhammad.

| Read this | For |
|---|---|
| this page | the order of work and the rules |
| `docs/deployment-guide.md` | installing tools, cluster, Jenkins, demonstrations, evidence names |
| `docs/frontend-handoff.md` | the screens, the API they call, running the backend locally |
| `docs/taaha-implementation-plan.md` | acceptance criteria for each story, delivery steps and submission evidence |
| `Project.pdf` §2, §4, §6 and `Project_Guide.pdf` §3, §4, §8, §9, §12 | what the markers check |

---

## What you create yourself (never commit any of it)

| Thing | Where it comes from | Used for |
|---|---|---|
| `.env` | `cp .env.example .env`, then fill it in (frontend guide) | running the backend locally |
| Groq API key | console.groq.com → API Keys (free) | `.env` and the Kubernetes Secret |
| Docker Hub account + access token | hub.docker.com (free) | the Jenkins "Push" stage |
| Kubernetes Secret `app-secrets` | the command in deployment guide 4.2 | the cluster |
| Jenkins credentials `kubeconfig`, `dockerhub` | deployment guide 6.2 | Jenkins |

The knowledge base (2,057 cards) comes from `jobs/ingestion/snapshot/kb_snapshot.jsonl.gz` in the
repo, both locally and in the cluster. The fine-tuned model is downloaded from the GitHub release
`scorer-lora-v1` by the `model-import` Job.

---

## Order of work

### Step 1 — Set up your machine and get the code (half a day)
Deployment guide **Parts 1–3**. Finish with the test suite passing (`pytest -q`) on `dev`.

### Step 2 — Run the backend locally and learn the API (1–2 hours)
Frontend guide, **"Running the backend locally"**. Open `http://localhost:8000/docs`, register,
set a profile, and try `POST /validate` with the six scores (no model needed) to see a verdict.

### Step 3 — Deploy a thin version to minikube early
Deployment guide **Part 4**, even before the UI exists. The spec warns against leaving Docker,
Jenkins and Kubernetes to the last days. Record `K801_all-pods-running` as soon as it works.

### Step 4 — Build the UI (the largest part)
Frontend guide. A sensible order, each in its own branch and pull request:
1. Login / register and the profile form (U1).
2. Validate with manual scores and the **verdict card** (U6, U10): gates, six scores with evidence
   ids, weights, confidence, stability.
3. Live progress from `GET /runs/{id}/events` (U3), clarifying question (U5), approval prompt (U4).
4. Discover with ranked results (U2).
5. Challenge (U8), what-if version 2 (U7), history and compare (U9).
6. Component tests for each screen, and `services/ui/Dockerfile` (multi-stage, non-root, pinned
   versions; e.g. build with Node, serve with an unprivileged nginx image on port 8080).

### Step 5 — Put the UI into the platform (nobody has done this yet; it is yours)
| File | Change |
|---|---|
| `k8s/11-ui.yaml` (new) | `ui` Deployment + Service (port 80 → container 8080), probes, requests/limits, non-root |
| `k8s/07-ingress.yaml` | already routes `/` to Service `ui` and `/api` to the gateway; nothing to change |
| `scripts/deploy_minikube.sh` | add `ui` to `SERVICES`, apply `11-ui.yaml`, add `ui` to the rollout wait loop |
| `Jenkinsfile` | add `ui` to `SERVICES` and `DEPLOYS` |
| `scripts/push_images.sh` | add `ui` to the default service list |
| `.github/workflows/pr-checks.yml` | add `ui` to the image matrix and a job that runs the UI component tests (`actions/setup-node`) |

The UI must read the API address at **runtime** (e.g. `/config.js` written at container start from
an environment variable). On Kubernetes the address is simply `/api` (the Ingress strips it).

### Step 6 — Demonstrations and evidence
Deployment guide **Parts 5, 6 and 8**: NetworkPolicy test, rollout and rollback, requests/limits
from `kubectl top` (commit them), Jenkins green/failing/nightly runs, GitHub Actions green/failing
runs, and the interface screenshots `UI01`–`UI06`. Use the exact evidence names from Part 8.

### Step 7 — Report sections you write
Platform (pipeline, Kubernetes design, how requests and limits were measured) and the interface.
Muhammad assembles the final PDF.

---

## Rules that keep things smooth

- **Your own identity on every commit:** `git config --global user.name "Taaha Urfan"` and your
  GitHub email. The contribution table must match `git log`.
- **One branch per task, pull request into `dev`:** `git switch dev && git pull && git switch -c
  ui/login-profile` → commit → `git push -u origin ui/login-profile` →
  `gh pr create --base dev --fill`. Muhammad reviews and merges; you review his pull requests too.
- **Conventional commit messages:** `feat(ui): add verdict card`, `perf(k8s): set requests from
  kubectl top`, `docs(evidence): add NetworkPolicy test`.
- **Before every commit:** `git status` — never commit `.env`, keys, tokens, kubeconfig files or
  `models/`. Run `pytest -q` if you touched Python.
- **AI tools are allowed, but log them:** add a row to `docs/ai-usage-log.md` for each
  AI-assisted change (date, tool, what you asked for, what you changed yourself, why). The marker
  compares it with the git history, so be specific and honest.
- **Keep the backend contract:** if the UI needs an API change, open an issue or ask Muhammad;
  don't edit `services/` backend code without a review.
- **Track your hours** for the contribution table.

## When something breaks

1. Check the troubleshooting tables in the deployment guide (Part 10) and the frontend guide.
2. Read the logs: `kubectl logs deploy/<name> -n idea-validator`, `kubectl describe pod <pod>`,
   Jenkins → build → Console Output, GitHub → Actions → failed job.
3. Ask Muhammad only for backend behaviour (API responses, verdict logic); platform and UI
   decisions are yours.

## Done means

- [ ] All pods Running on minikube, including `ui`; NetworkPolicy test passes
- [ ] Jenkins: one green run, one failing run, one nightly eval; GitHub Actions: one green, one failing
- [ ] Rollout and rollback demonstrated; requests/limits committed with the measurement table
- [ ] All ten user stories (U1–U10) usable in the UI, with component tests in CI
- [ ] Every evidence file from deployment guide Part 8 that is marked "Taaha" is in `docs/evidence/`
- [ ] Your AI-usage log rows and your part of the contribution table filled in
