# Deployment Checklist — M14 Platform (owner: Member 1, `m-aun-005`)

Everything needed to build, ship and run the system on Kubernetes. The backend is done and tested
(53 tests, `ruff`, `mypy`); none of the platform files below have been run yet, so expect to fix
things. The frontend is owned by Taaha Urfan (`T-Urfan`, see `docs/frontend-handoff.md`); its image
and Service (`ui`) plug into the Ingress and the pipelines below.

## What already exists

| Piece | Where | State |
|---|---|---|
| 11 Dockerfiles (multi-stage, non-root) | `services/*/Dockerfile` | Written, never built |
| Kubernetes manifests (`idea-validator` namespace) | `k8s/00`–`08` | Written, never applied |
| PR checks (lint, types, tests, retrieval gate, behaviour eval, image build + Trivy, manifest check) | `.github/workflows/pr-checks.yml` | Written, never run |
| Jenkins pipeline (build → push → deploy → smoke → nightly eval) | `Jenkinsfile`, `scripts/*.sh` | Written, never run |
| Local dev stack | `docker-compose.yml` | Only Postgres, gateway, verdict, Redis |

Images: `gateway verdict tools kb analyst scorer critic agentops orchestrator scouts model_server`,
plus `ui` once the frontend exists (add it to `Jenkinsfile`, `scripts/push_images.sh`, the PR-check
matrix, and a `ui` Deployment + Service; also add a UI component-test job to `pr-checks.yml`).
On Kubernetes, `SERVICE_MODE=http`: the gateway hands runs to the orchestrator
(`POST /execute/{run_id}`), which calls KB, analyst, verdict, critic and agentops over the network.
Only the `tools` pods (label `role: egress-tools`) may reach the internet.

## Known gaps to fix first

1. **No database migrations on the cluster.** Nothing runs `alembic upgrade head` against the
   cluster Postgres. Add a migration Job (or an initContainer on the gateway) using the gateway
   image (it contains `alembic/`).
2. **The cluster knowledge base is empty.** The 2,057 cards live in `local_dev.db` (SQLite) on
   the laptop. Either run the ingestion/scout jobs in the cluster or write a one-off copy job.
   Without cards, every verdict is INSUFFICIENT EVIDENCE.
3. ~~Verdict rules from the ConfigMap~~ — done. `verdict-config` holds `verdict.yaml` and is
   mounted at `/etc/verdict` in the verdict, gateway and orchestrator pods and the eval Job
   (`VERDICT_CONFIG_PATH`). After changing `config/verdict.yaml`, run
   `python scripts/sync_verdict_configmap.py` and `kubectl apply -f k8s/01-configmap.yaml`;
   pods pick the change up within about a minute without a rebuild. A test fails if the two
   copies drift. The verdict pod reports not ready (503) if the rules file is missing.
4. ~~Ingress `/api` prefix~~ — done. `idea-validator-api` rewrites `/api/...` to the gateway
   (SSE buffering off, 600 s read timeout); `idea-validator-ui` routes `/` to the `ui` Service,
   which exists once the frontend is built. Needs `minikube addons enable ingress`.
5. ~~`MODEL_GGUF_URL`~~ — done: points to the `scorer-lora-v1` release asset.
6. **Image names** in manifests are `registry/<svc>:abc1234`; Jenkins rewrites them with
   `kubectl set image`, but the first `kubectl apply` needs real names (or build straight into
   minikube with `eval $(minikube docker-env)` and use `imagePullPolicy: IfNotPresent`).
7. **Only one scout CronJob** (`scout-hn`). Add GitHub and YC (the spec wants 3+ sources).
8. **Requests/limits are guesses.** Enable `metrics-server`, run a load, read `kubectl top pods`,
   and set them from measurements (the report must say how). The HPA also needs metrics-server.

## Suggested order

1. Repo setup (with Taaha): protect `main` (PRs only, required checks, 1 review from the other
   member); create the deliberate merge-conflict PR and screenshot it.
2. Make `pr-checks` green on a PR; capture one green and one failing run.
3. Build every image locally; `docker compose` with all services (`SERVICE_MODE=http`).
4. Cluster (16 GB machine): `minikube start --driver=docker --cni=calico --memory=6g --cpus=4`,
   `minikube addons enable ingress metrics-server`.
5. Secret: `kubectl create secret generic app-secrets -n idea-validator --from-literal=...`
   (keys in `k8s/02-secrets.yaml.example`; never commit real values).
6. Apply `k8s/00`–`08`, run migrations, load cards, import the model; all pods Running.
7. NetworkPolicy test: from a non-tools pod `curl https://example.com` fails; from a tools pod it
   works. Screenshot both.
8. Jenkins in a container with Docker and kubeconfig (as a Jenkins credential), SCM polling every
   2 minutes; one green and one failing run; nightly eval stage.
9. Rollout and rollback: deploy a new gateway image, then `kubectl rollout undo deploy/gateway`.

## Screenshots this part owns (Project.pdf §6)
Protected `main` with required checks; merge-conflict PR; green and failing GitHub Actions run;
green and failing Jenkins run; all pods running; a rollout and a rollback; the NetworkPolicy test.

## Report sections this part owns
Platform: pipeline, Kubernetes design, how requests and limits were measured.
