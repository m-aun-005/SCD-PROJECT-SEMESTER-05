# Taaha’s implementation and submission plan

Taaha owns M1 web UI and M14 platform delivery. Aoun owns the gateway, orchestration, data, scoring and AgenticOps. Use the project description sections 2, 4 and 6 for acceptance and the setup guide sections 3, 4, 8, 9 and 11 for interfaces, delivery and reporting. [Project description](../Project.pdf) · [Setup guide](../Project_Guide.pdf)

## 1. Prepare the development and cluster environments

- Work from the current `dev` baseline and use task branches for review. The first local branch is `ui/login-profile`. Keep UI, infrastructure and documentation changes in focused commits before opening pull requests into `dev`.
- Start the SQLite gateway, apply Alembic migrations, and seed the knowledge-base snapshot for citation and agent demonstrations. Start the UI on port 5173. Use manual validation for a deterministic demo and a configured model for autonomous runs.
- Run Minikube with Docker and Calico. The current Windows host offers 7.8 GB to Docker. The attempted Minikube settings were 6400 MB, four CPUs and Kubernetes v1.31.4. Windows rejected the permissions change on Minikube's SSH key. The separate `scd-demo` kind cluster is the fallback for local manifest checks. Enable ingress and metrics-server. Create cluster credentials locally and keep them out of the repo.
- Acceptance. The live gateway responds to health and readiness, Calico is running, and `kubectl top` returns CPU and memory for pods.

## 2. Deliver the student workflows

| Story | Implementation | Acceptance |
|---|---|---|
| U1 | Registration, sign-in, session expiry and editable profile | Sign in, change the profile, reload and verify persisted fields. Confirm Discover and Validate use the saved profile. |
| U2 | Discover form and ranked results with evidence references, including links for snapshot citations | Run a niche search with a real model, review rank and reasons, open a suggested idea’s verdict. |
| U3 | Authenticated SSE activity stream, agent steps, cumulative spend and reconnect | Verify a real run shows new events as they arrive. Reload the run URL and verify replay does not duplicate events. |
| U4 | Cost and action shown before approve or decline | Trigger a budget pause in a controlled test. Approve once and see progress resume. Decline in a separate run and see the stopped state. |
| U5 | Idea form, agent intake and clarification prompt | Omit an estimate, answer the numeric or text question and verify the same run completes. |
| U6 | Verdict card, gates, expandable score rows, citation links, confidence, weights and sensitivity | Compare the displayed values with the gateway payload. Open a source from the snapshot and inspect a stability flip. |
| U7 | Engine-proposed what-if changes and new version | Apply a proposal, confirm the version number increments, and follow a re-score when the gateway starts one. |
| U8 | Challenge a displayed claim and render the critic’s result | Use a cited claim to verify a defended or removed result with its reason. Check history when the decision creates a version. |
| U9 | Browse saved ideas, open versions and compare two ideas across six scores | Verify the values and delta direction against the gateway and show unavailable values for abstentions. |
| U10 | Explain evidence abstention with summary and gate reasons | Submit a manual validation with fewer than three sources. Confirm the result shows the missing inputs without a numerical recommendation. |

### Interface and API follow-through

- Keep the sidebar, forms, cards, tables, focus states and responsive behavior consistent across screens. Check desktop and mobile widths in Chrome, keyboard navigation and reduced-motion preferences.
- Maintain the gateway as the only application API. The UI uses an anonymous public citation index built from the shipped snapshot and links profile citations to the profile. Propose a gateway citation lookup with Aoun for citations ingested after that snapshot, then add integration coverage when the contract is approved.
- Review the hosted-model route with Aoun. The current cluster blocks public egress from the orchestrator, while its LLM client calls an external provider. Route hosted model calls through M5 or configure an approved in-cluster model endpoint before collecting live Discover and approval evidence.

## 3. Package and ship the UI

- Build the UI with the locked dependencies in a pinned Node stage and serve it as UID 101 in unprivileged nginx on port 8080. Verify `/health`, `/ready` and the runtime `/config.js` with two different API bases.
- Deploy the UI and Service using `k8s/11-ui.yaml`. Confirm `/` reaches nginx, `/api` reaches the gateway, and the browser can register and save a profile through the cluster URL. Check the UI pod has no public internet access.
- Wire UI component tests, type-check and build into GitHub Actions. Include the UI image in the build and scan matrix. Have the repository owner require the new job on protected `main`.
- Include the UI in Jenkins build, push, deployment and smoke tests. Configure the registry credentials and kubeconfig in Jenkins. Exercise a green build, deliberately failing build on a throwaway branch, and a nightly evaluation run. Verify a red build stops before promotion.
- Record idle and under-load metrics. Update resource requests and limits using observed CPU and memory for each workload, then verify the gateway HPA and record the measurement table. The initial UI values are starting values.

## 4. Capture evidence and assemble the handoff

1. Collect UI01–UI06 in order. Profile, Discover results, verdict card, challenge, what-if version 2 and insufficient evidence.
2. Collect K801, NP01/NP02, RL01–RL04 and RS01–RS04 with commands, output, captions and matching screenshot names. Record a successful rollout, a bad release that keeps the previous replica available and a rollback.
3. Collect GA01/GA02 and JK01–JK03. Re-create a genuine README conflict with the partner and capture GH03/GH04. The existing verdict branch currently merges cleanly into `dev`.
4. Write the interface and platform portions of the report. Cover the gateway and ingress flow, one worked validation, the CI/CD gates, Kubernetes design, measurements and any open limits. Aoun assembles the report within the 10-page limit, excluding screenshots.
5. Complete the AI-usage log and contribution table with actual review, PR and hour information. Both partners review and sign the table. Keep credentials and generated demo accounts out of the evidence.

Use the exact filenames and commands in the [deployment guide](deployment-guide.md). Keep the proof for every acceptance criterion with the corresponding issue and pull request.

## Local verification recorded

The `scd-demo` cluster served the UI and gateway through ingress. Chrome exercised profile editing, clarification, verdicts, a source link, what-if, challenge, abstention and comparison. The fine-tuned `scorer-lora@v2` model answered a completion request from inside the cluster. The cluster, Calico probe, UI rollout and rollback, and resource samples come from the local working tree based on `dd86f6c`. [Pod status](evidence/logs/K801_all-pods-running.txt) · [NetworkPolicy result](evidence/logs/NP01_networkpolicy-test.txt) · [UI rollback](evidence/logs/RL03_rollback.txt) · [Resource measurements](evidence/logs/RS03_requests-limits-table.md)
