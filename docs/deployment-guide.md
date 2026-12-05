# Deployment Guide — M14 Platform (owner: Taaha Urfan, `T-Urfan`)

Everything needed to take the project from a fresh laptop to a running Kubernetes deployment with
Jenkins, and to record the evidence the report needs. Follow the parts in order. Every command is
meant to be typed in the **Ubuntu (WSL) terminal** unless it says *Windows* or *browser*.

Backend questions: Muhammad Aoun (`m-aun-005`). The frontend guide is `docs/frontend-handoff.md`.

---

## Part 0 — What you are deploying

| Piece | Where |
|---|---|
| 14 images (gateway, verdict, tools, kb, analyst, scorer, critic, agentops, orchestrator, ideation, validators, scouts, ui, model_server) | `services/*/Dockerfile` |
| Kubernetes manifests, namespace `idea-validator` | `k8s/00`–`k8s/10` |
| One-command build + deploy for minikube | `scripts/deploy_minikube.sh` |
| Smoke test / NetworkPolicy test / evidence recorder | `scripts/smoke_test.sh`, `scripts/test_networkpolicy.sh`, `scripts/evidence.sh` |
| Jenkins (image, compose file, pipeline) | `jenkins/`, `Jenkinsfile` |
| GitHub Actions (pull-request checks) | `.github/workflows/pr-checks.yml` |

On the cluster the gateway hands runs to the orchestrator, which calls the other modules over the
network (`SERVICE_MODE=http`). Only the `tools` pods may reach the internet (NetworkPolicy), apart
from the one-off model download Job. Hosted model calls therefore go through `tools`
(`LLM_BASE_URL=http://tools:8003/llm`, forwarded to `LLM_UPSTREAM_BASE_URL` in the ConfigMap). To use
another provider, change `LLM_UPSTREAM_BASE_URL`; do not put `LLM_BASE_URL` in the Secret. The
`qdrant` StatefulSet holds the card vectors and is filled by the `kb-seed` Job.
The knowledge base (2,057 cards) is loaded from `jobs/ingestion/snapshot/kb_snapshot.jsonl.gz`
by a Job, so the cluster does not depend on any website being up.

---

## Part 1 — Your machine

- Windows 10/11 with WSL2 and **Ubuntu 24.04**, or native Ubuntu.
- **16 GB RAM** (minikube gets 8 GB), 4 CPU cores, **40 GB free disk**.
- A GitHub account (`T-Urfan`) and a free **Docker Hub** account (for the Jenkins "Push" stage).
- A free **Groq** API key (console.groq.com → API Keys). Use your own key; never paste it into
  the repository or a chat.

**Windows — give WSL enough memory.** Create `C:\Users\<you>\.wslconfig`:

```ini
[wsl2]
memory=12GB
processors=4
swap=8GB
```

Then in PowerShell: `wsl --shutdown`, and reopen Ubuntu.

---

## Part 2 — Install the tools (once)

Run these in order.

```bash
sudo apt update && sudo apt install -y git curl ca-certificates python3.12-venv build-essential gh
```

**Docker:** install **Docker Desktop** on Windows → Settings → Resources → **WSL Integration** →
enable **Ubuntu-24.04** → Apply & restart. Then, in Ubuntu:

```bash
docker run --rm hello-world
```

**kubectl and minikube** (pinned to the same Kubernetes version as the cluster):

```bash
curl -LO https://dl.k8s.io/release/v1.31.4/bin/linux/amd64/kubectl && sudo install -m 0755 kubectl /usr/local/bin/kubectl && rm kubectl
```

```bash
curl -LO https://storage.googleapis.com/minikube/releases/latest/minikube-linux-amd64 && sudo install minikube-linux-amd64 /usr/local/bin/minikube && rm minikube-linux-amd64
```

Check everything:

```bash
git --version && docker version --format '{{.Server.Version}}' && kubectl version --client && minikube version && gh --version
```

---

## Part 3 — Get the code

1. **Accept the invitation** to `m-aun-005/SCD-PROJECT-SEMESTER-05` (GitHub email or
   github.com/notifications). Without it you cannot push.
2. **Set your identity** so commits count as yours (use the email on your GitHub account):

```bash
git config --global user.name "Taaha Urfan"
```

```bash
git config --global user.email "<the email on your GitHub account>"
```

3. **Log in to GitHub** (choose GitHub.com → HTTPS → Login with a web browser):

```bash
gh auth login
```

4. **Clone and switch to the shared branch:**

```bash
cd ~ && git clone https://github.com/m-aun-005/SCD-PROJECT-SEMESTER-05.git && cd SCD-PROJECT-SEMESTER-05 && git switch dev
```

5. **Optional sanity check** (proves the code works on your machine before you deploy it):

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt && pytest -q
```

6. **Start a branch for your work** (one branch per task, see Part 9):

```bash
git switch -c deploy/minikube-setup
```

---

## Part 4 — Start the cluster and deploy

### 4.1 Start minikube with Calico (NetworkPolicy only works with Calico/Cilium)

```bash
minikube start --driver=docker --cni=calico --cpus=4 --memory=8192 --disk-size=40g --kubernetes-version=v1.31.4
```

```bash
minikube addons enable ingress && minikube addons enable metrics-server
```

```bash
kubectl get nodes && kubectl get pods -n kube-system -l k8s-app=calico-node
```

The node must be `Ready` and the calico pod `Running`.

### 4.2 Namespace and Secret

```bash
kubectl apply -f k8s/00-namespace.yaml
```

Create the Secret. Replace the two `<…>` values; the Postgres user **must** stay `idea_user`
(the readiness probe uses it). The JWT secret is generated for you.

```bash
PGPASS='<choose a strong password>' && kubectl create secret generic app-secrets -n idea-validator \
  --from-literal=POSTGRES_USER=idea_user \
  --from-literal=POSTGRES_PASSWORD="$PGPASS" \
  --from-literal=DATABASE_URL="postgresql+psycopg://idea_user:${PGPASS}@postgres:5432/idea_validator" \
  --from-literal=JWT_SECRET_KEY="$(openssl rand -hex 32)" \
  --from-literal=LLM_API_KEY='<your Groq API key>'
```

Optional: add `--from-literal=GITHUB_TOKEN='<a GitHub token>'` for a higher GitHub API limit in the
scout CronJob. Never put these values in a file in the repository. `k8s/02-secrets.yaml.example` only shows the
key names.

### 4.3 Build every image and deploy (one command)

```bash
./scripts/deploy_minikube.sh
```

What it does, in order: builds the images **inside minikube** tagged with the current commit
(`local/<service>:<sha>`), applies config and data stores, waits for Postgres, runs the
**db-migrate** and **kb-seed** Jobs, then deploys all services, CronJobs, NetworkPolicies and
Ingress, and waits until every Deployment is ready. The first run takes 20–40 minutes
(`model_server` compiles llama.cpp). To skip that image: `SKIP_MODEL_SERVER=1 ./scripts/deploy_minikube.sh`.
To redeploy without rebuilding: `SKIP_BUILD=1 ./scripts/deploy_minikube.sh`.

The `model-import` Job downloads the fine-tuned model (~1 GB) from the GitHub release into the
model volume; `model-server` becomes ready after that (a few minutes).

### 4.4 Check it works

```bash
kubectl get pods -n idea-validator -o wide
```

```bash
./scripts/smoke_test.sh
```

Reach the API through the Ingress (leave this running in a second terminal):

```bash
kubectl port-forward -n ingress-nginx svc/ingress-nginx-controller 8088:80
```

```bash
curl -s http://localhost:8088/api/health && curl -s http://localhost:8088/api/ready
```

To browse every endpoint, forward the gateway directly (Swagger loads `/openapi.json` from the
root, so use this instead of the Ingress) and open `http://localhost:8000/docs`:

```bash
kubectl port-forward -n idea-validator svc/gateway 8000:8000
```

---

## Part 5 — Required demonstrations (record each one, Part 8 has the names)

### 5.1 All pods running

```bash
scripts/evidence.sh K801_all-pods-running kubectl get pods -n idea-validator -o wide
```

Screenshot the terminal: `K801_all-pods-running.png`.

### 5.2 NetworkPolicy: only M5 reaches the internet

```bash
scripts/evidence.sh NP01_networkpolicy-test ./scripts/test_networkpolicy.sh
```

Expected: gateway **BLOCKED**, tools **REACHED**, both lines `PASS`. Screenshot:
`NP01_networkpolicy-test.png`. Also save the policies:

```bash
scripts/evidence.sh NP02_networkpolicies kubectl get networkpolicy -n idea-validator
```

### 5.3 Rollout and rollback

A good rollout (new image tag of the same build):

```bash
TAG=$(git rev-parse --short HEAD) && eval "$(minikube docker-env)" && docker tag local/gateway:$TAG local/gateway:v2 && eval "$(minikube docker-env --unset)"
```

```bash
kubectl set image deploy/gateway gateway=local/gateway:v2 -n idea-validator && scripts/evidence.sh RL01_rollout kubectl rollout status deploy/gateway -n idea-validator
```

A bad release, then the rollback:

```bash
kubectl set image deploy/gateway gateway=local/gateway:broken -n idea-validator && sleep 30 && scripts/evidence.sh RL02_bad-release kubectl get pods -n idea-validator -l app=gateway
```

The new pod shows `ErrImagePull`/`ImagePullBackOff` while the old pods keep serving
(`maxUnavailable: 0`). Now roll back:

```bash
scripts/evidence.sh RL03_rollback kubectl rollout undo deploy/gateway -n idea-validator && kubectl rollout status deploy/gateway -n idea-validator && scripts/evidence.sh RL04_rollout-history kubectl rollout history deploy/gateway -n idea-validator
```

Screenshots: `RL01_rollout.png`, `RL02_bad-release.png`, `RL03_rollback.png`.

### 5.4 Requests and limits from measurements

1. Idle usage:

```bash
scripts/evidence.sh RS01_top-idle kubectl top pods -n idea-validator
```

2. Put the system under load (second terminal: the port-forward from 4.4 must be running), then
   measure while it runs:

```bash
seq 2000 | xargs -P 20 -I{} curl -s -o /dev/null http://localhost:8088/api/health & sleep 20 && scripts/evidence.sh RS02_top-under-load kubectl top pods -n idea-validator; wait
```

3. For each service set `requests` ≈ 1.5 × the usage under load (rounded up, at least `50m` CPU
   and `64Mi` memory) and `limits` ≈ 2–3 × requests, in `k8s/04-services-deployments.yaml` and
   `k8s/08-orchestrator-analyst-model.yaml`. Write the table you used into
   `docs/evidence/logs/RS03_requests-limits-table.md` (service, idle, under load, request, limit).
4. Apply and show the autoscaler:

```bash
SKIP_BUILD=1 ./scripts/deploy_minikube.sh && scripts/evidence.sh RS04_hpa kubectl get hpa -n idea-validator
```

Screenshots: `RS01_top-idle.png`, `RS02_top-under-load.png`, `RS04_hpa.png`.
Commit message: `perf(k8s): set requests and limits from kubectl top measurements`.

---

## Part 6 — Jenkins (delivery pipeline)

### Local kind setup on Windows

If Minikube cannot start, run the Jenkins container on the existing kind network with `docker compose -f jenkins/docker-compose.kind.yml up -d --build`. The kind Compose file uses the Docker Desktop socket and binds Jenkins to loopback. The namespace-scoped role for this cluster is in `jenkins/kind-rbac.yaml`. It permits deployments, smoke checks and evaluation jobs in `idea-validator`.

If checkout reports that GitHub cannot be resolved, attach the Docker Desktop bridge as Jenkins' preferred outbound network with `docker network connect --gw-priority 1 bridge scd-jenkins`. Keep Jenkins connected to kind for cluster access.

Inside Jenkins, the cluster API address is `https://scd-demo-control-plane:6443`. Use the cluster CA and an expiring token for the `jenkins-delivery` service account when installing the secret-file credential named `kubeconfig`. Renew the token before its expiry for a later demo. Configure `dockerhub` and `REGISTRY` as described below before enabling the repository delivery pipeline.

Choose `RUN_NIGHTLY_EVAL` under **Build with Parameters** to include evaluation in a manually triggered delivery run. The scheduled nightly run includes evaluation automatically.

The local kind smoke job, deliberately failing build and manually triggered evaluation are recorded separately. [Local Jenkins verification](evidence/logs/Jenkins_kind-verification.txt)

### 6.1 Start Jenkins next to minikube

```bash
export MINIKUBE_IP=$(minikube ip) && docker compose -f jenkins/docker-compose.yml up -d --build
```

```bash
docker exec jenkins cat /var/jenkins_home/secrets/initialAdminPassword
```

Browser: `http://localhost:8080` → paste the password → **Install suggested plugins** → create
your admin user.

### 6.2 Credentials (never in the repository)

1. **kubeconfig** — create a file Jenkins can use from inside the minikube network:

```bash
kubectl config view --flatten --minify --context minikube | sed "s#server: https://127.0.0.1:[0-9]*#server: https://$(minikube ip):8443#" > ~/jenkins-kubeconfig.yaml
```

   Jenkins → Manage Jenkins → Credentials → (global) → Add → **Secret file**, ID **`kubeconfig`**,
   upload `~/jenkins-kubeconfig.yaml`. Then delete the local copy: `rm ~/jenkins-kubeconfig.yaml`.
2. **Docker Hub** — Docker Hub → Account settings → Personal access tokens → create one with
   Read & Write. Jenkins → Add → **Username with password**, ID **`dockerhub`**, username = your
   Docker Hub user, password = the token.
3. **Registry** — Manage Jenkins → System → Global properties → Environment variables → add
   `REGISTRY` = `docker.io/<your Docker Hub user>`.

### 6.3 Create the pipeline job

Do this after Muhammad has merged `dev` into `main` (the pipeline builds `main`).
New Item → name `idea-validator` → **Pipeline** → Pipeline: *Pipeline script from SCM* → SCM
**Git** → Repository URL `https://github.com/m-aun-005/SCD-PROJECT-SEMESTER-05.git` → Branch
`*/main` → Script Path `Jenkinsfile` → Save. The Jenkinsfile polls GitHub every 2 minutes and
runs the evaluation nightly.

Click **Build Now**. Stages: Checkout → Build → Push → Deploy → Smoke (→ Eval on the nightly run).

### 6.4 Green and failing runs

- **Green run:** let a normal build finish. Screenshot the Stage View: `JK01_jenkins-green-run.png`.
- **Failing run:** on a throw-away branch break one Dockerfile (e.g. change `FROM python:3.12-slim`
  to `FROM python:does-not-exist` in `services/verdict/Dockerfile`), point the job's branch at it,
  build, screenshot the red Build stage and the console line "nothing was deployed":
  `JK02_jenkins-failing-run.png`. Point the job back to `*/main` and delete the branch.
- **Nightly eval:** Build with the timer or wait for it; screenshot: `JK03_jenkins-nightly-eval.png`.

---

## Part 7 — GitHub evidence you share with Muhammad

Repository settings are done by Muhammad (owner). You take part in the pull-request evidence:

- Review and approve Muhammad's pull request `dev → main` (protected `main` needs one approval).
- The deliberate merge conflict: branches `docs/readme-intro-workflows` and
  `docs/readme-intro-verdict` already conflict on README line 3. Open one PR each into `dev`
  (or Muhammad opens one and you the other); merge the first; on the second click **Resolve
  conflicts**, keep one sentence, mark resolved, merge.
- GitHub Actions runs on every pull request. One green run and one failing run are needed
  (a failing run: push a branch with a deliberately failing test and open a PR, screenshot, close
  the PR without merging).

---

## Part 8 — Evidence: how to record and how to name it

**Where:** screenshots in `docs/evidence/screenshots/`, command output in `docs/evidence/logs/`
(created by `scripts/evidence.sh`, which stamps date, commit and the exact command).

**How to take a screenshot:** Windows `Win + Shift + S` → select the window → the Snipping Tool
saves it in `Pictures\Screenshots`. Terminal screenshots must show the command and its output;
browser screenshots must show the URL bar. Copy files into the repo from Windows Explorer at
`\\wsl.localhost\Ubuntu-24.04\home\<your-user>\SCD-PROJECT-SEMESTER-05\docs\evidence\screenshots`.

**Name:** `<ID>_<short-kebab-description>.png` — the same ID for the screenshot and its log.

| ID | What it shows | Who |
|---|---|---|
| GH01_protected-main-rule | Branch protection rule on `main` (PR, 1 approval, required checks) | Muhammad |
| GH02_pr-with-required-checks | A pull request into `main` showing the required checks | Muhammad |
| GH03_merge-conflict | The PR page saying "This branch has conflicts" | Taaha / Muhammad |
| GH04_merge-conflict-resolved | The resolved and merged conflict PR | Taaha / Muhammad |
| GA01_actions-green-run | A green GitHub Actions run | Taaha |
| GA02_actions-failing-run | A failing GitHub Actions run | Taaha |
| JK01_jenkins-green-run | Jenkins Stage View, all stages green | Taaha |
| JK02_jenkins-failing-run | Jenkins failing at Build, "nothing was deployed" | Taaha |
| JK03_jenkins-nightly-eval | Nightly run with the Eval stage | Taaha |
| K801_all-pods-running | `kubectl get pods` with everything Running/Completed | Taaha |
| NP01_networkpolicy-test | gateway BLOCKED, tools REACHED | Taaha |
| RL01_rollout | Successful rollout to a new image | Taaha |
| RL02_bad-release | Bad image: new pod failing, old pods still serving | Taaha |
| RL03_rollback | `kubectl rollout undo` and status | Taaha |
| RS01_top-idle / RS02_top-under-load | `kubectl top pods` idle and under load | Taaha |
| RS04_hpa | Gateway HorizontalPodAutoscaler | Taaha |
| UI01–UI06 | Profile, Discover results, verdict card, challenge, what-if v2, INSUFFICIENT EVIDENCE | Taaha (frontend) |
| AO01_trace / AO02_dashboard / AO03_drift-report | A run trace, the dashboard, a drift report | Muhammad |
| FT01_finetune-comparison / RT01_retrieval-result | Fine-tuning table, retrieval quality result | Muhammad |

---

## Part 9 — Pushing your work and how Muhammad receives it

1. Small, single-purpose commits with conventional messages, e.g.
   `perf(k8s): set requests and limits from kubectl top measurements`,
   `docs(evidence): add kubernetes and jenkins evidence`.

```bash
git add <the files you changed> && git commit -m "<type(scope): message>"
```

2. Push your branch and open a pull request into `dev`:

```bash
git push -u origin deploy/minikube-setup
```

```bash
gh pr create --base dev --title "<what this PR does>" --body "<what changed and how you tested it>"
```

3. **Never commit:** `.env`, any kubeconfig, secret values, the Groq key, the Docker Hub token,
   `models/`. `git status` before every commit; `.gitignore` already blocks the common ones.
4. Muhammad gets a GitHub notification, reviews **Files changed**, approves and merges into `dev`
   (use *Create a merge commit* so your commits keep your name).
5. Before starting the next task, update your copy:

```bash
git switch dev && git pull && git switch -c deploy/<next-task>
```

Muhammad receives everything the same way: `git switch dev && git pull` gives him your manifests,
scripts and `docs/evidence/` for the report.

---

## Part 10 — Troubleshooting

| Symptom | Fix |
|---|---|
| `ImagePullBackOff` for `local/...` images | The image was not built inside minikube: re-run `./scripts/deploy_minikube.sh` (it uses `minikube docker-env`). |
| `db-migrate` or `kb-seed` not completing | `kubectl logs job/db-migrate -n idea-validator`; usually the Secret's `DATABASE_URL` password differs from `POSTGRES_PASSWORD`. Delete the Secret, recreate it (4.2), redeploy. |
| `model-server` not ready | Wait for `kubectl logs job/model-import -n idea-validator` to finish, or deploy with `SKIP_MODEL_SERVER=1` (scoring falls back to the hosted model). |
| Gateway reaches the internet in the NetworkPolicy test | Calico is not running: `minikube delete` and start again with `--cni=calico`. |
| Jenkins cannot reach the cluster | `export MINIKUBE_IP=$(minikube ip)` before `docker compose up`, and recreate the kubeconfig credential (6.2) after any `minikube delete`. |
| Runs end with "No language model configured" | The Secret has no valid `LLM_API_KEY`. |
| Pods `Pending` with "Insufficient memory" | Give minikube more memory (`minikube stop`, `minikube start --memory=10240 ...`) or raise WSL memory. |

---

## Report sections you own

Platform: pipeline (Actions + Jenkins), Kubernetes design (the objects above), and how requests and
limits were measured (Part 5.4, with your table).
