# Student interface and platform

## Student interface

The browser uses a single Kubernetes ingress for the React workspace and FastAPI gateway. The workspace includes profile editing, Discover, Validate, history and comparison. During a run it displays agent events and spending and provides forms for clarifications and approvals. Verdict cards show the evidence gates, dimension scores and source references. An insufficient-evidence verdict explains the failed gate and omits the weighted score.

The Chrome walkthrough supplied six manual scores. The weighted result was 70.5 against a GO threshold of 71, producing PIVOT. Applying an engine proposal saved a new idea version. A separate challenge removed a claim with an unresolved citation. The hosted Discover run for student productivity tools returned five ranked ideas for $0.018428. Two low-budget runs paused before spending. Declining stopped one at zero cost, and approving the other resumed it through the Groq-enabled gateway. [Discover capture](evidence/screenshots/UI02_discover-results.png) · [Approval log](evidence/logs/UI_spending-approval.txt)

## Platform and delivery

The UI uses a multi-stage Docker build and unprivileged nginx. The deployment sets the gateway URL at runtime. The local cluster used kind with Calico because Minikube hit a Windows SSH-key permissions error. The UI, gateway and fine-tuned scorer ran on the cluster. The network-policy check showed that tools could reach a public endpoint while the gateway could not. A deliberately invalid UI image failed to pull while the previous replica remained available. Rolling back restored the verified image.

The initial Kubernetes load test served 1,061 UI and gateway health requests in 36 seconds and the gateway scaled from two to five replicas. A separate hosted-agent run on the local Windows gateway produced one ranked result. The process peaked at 101.6% CPU, where 100% is one logical core, and 130.7 MiB resident memory versus 117.3 MiB at idle. During a single agent-mode validation on kind, the local model pod reached 1,994 millicores and 1,209 MiB in one sample. The scorers abstained and the run returned insufficient evidence. This measures the local scoring path. Representative sizing under a hosted Kubernetes workload still requires a provider route. GitHub Actions passed after the nginx runtime was patched. [Windows sample](evidence/logs/RS_agent-local-run.txt) · [Kubernetes sample](evidence/logs/RS_agent-kind-validation.txt)

Jenkins built and pushed 12 images to Docker Hub, rolled out the deployments on kind, and passed smoke checks. A separate intentionally invalid image build stopped before deployment. Both the manually requested evaluation and a real timer-triggered delivery run passed, with recall@5 of 1.0, verdict agreement of 93.33%, and six passing behaviour cases. [Docker Hub delivery](evidence/logs/JK_dockerhub-delivery.txt) · [Failure verification](evidence/logs/Jenkins_kind-verification.txt)
