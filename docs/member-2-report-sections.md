# Student interface and platform

## Student interface

The browser uses a single Kubernetes ingress for the React workspace and FastAPI gateway. The workspace includes profile editing, Discover, Validate, history and comparison. During a run it displays agent events and spending and provides forms for clarifications and approvals. Verdict cards show the evidence gates, dimension scores and source references. An insufficient-evidence verdict explains the failed gate and omits the weighted score.

The Chrome walkthrough supplied six manual scores. The weighted result was 70.5 against a GO threshold of 71, producing PIVOT. Applying an engine proposal saved a new idea version. A separate challenge removed a claim with an unresolved citation. Live Discover and approval evidence is pending hosted-model access.

## Platform and delivery

The UI uses a multi-stage Docker build and unprivileged nginx. The deployment sets the gateway URL at runtime. The local cluster used kind with Calico because Minikube hit a Windows SSH-key permissions error. The UI, gateway and fine-tuned scorer ran on the cluster. The network-policy check showed that tools could reach a public endpoint while the gateway could not. A deliberately invalid UI image failed to pull while the previous replica remained available. Rolling back restored the verified image.

The initial load test served 1,061 UI and gateway health requests in 36 seconds and the gateway scaled from two to five replicas. These measurements cover HTTP traffic. Agent-workload sizing remains pending. GitHub Actions is configured to test and build the UI. Jenkins is configured for build, push, deployment, smoke tests and nightly evaluation. [Cluster and delivery evidence](evidence/logs/)
