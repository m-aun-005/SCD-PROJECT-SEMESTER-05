# Minikube platform verification on WSL 2

Run on 5 December 2026 in Ubuntu 24.04 under WSL 2. The `scd-wsl` profile used Minikube 1.39.0, the Docker driver, containerd, Kubernetes 1.31.6, and Calico. It used the Kubernetes manifests at `62397a7` and the previously published Docker Hub application images tagged `362f60a`. Inside Ubuntu, kubectl used the Minikube node address after the loopback port stopped responding. The standard ingress-nginx and Metrics Server manifests were applied through that connection.

- [Pods and setup jobs](K801_all-pods-running.txt) show all long-running workloads ready, including the fine-tuned model server.
- [Service smoke checks](smoke.txt) cover gateway and verdict health, orchestrator readiness, and the UI's gateway configuration.
- [NetworkPolicy test](NP01_networkpolicy-test.txt) and [policy list](NP02_networkpolicies.txt) show the gateway blocked and the tools service reaching the public test endpoint.
- [Rollout](RL01_rollout.txt), [bad image pull](RL02_bad-release.txt), [rollback](RL03_rollback.txt), and [deployment history](RL04_rollout-history.txt) show the working release restored. Ingress continued to return HTTP 200.
- [Idle measurements](RS01_top-idle.txt), [load measurements](RS02_top-under-load.txt), and [autoscaler](RS04_hpa.txt) cover the gateway and UI. The [scale-up sample](RS04_hpa-scale-up.txt) records the HPA targeting five pods while new replicas were starting.

## HTTP load measurements

Four clients requested `/` and twenty requested `/api/health` for 112 seconds. The test recorded [36,885 successful responses and zero failures](load-results.txt).

| Workload | Highest idle sample | Highest load sample | Request | Limit |
|---|---:|---:|---:|---:|
| UI | 20m CPU, 3 MiB | 27m CPU, 4 MiB | 50m CPU, 64 MiB | 150m CPU, 128 MiB |
| Gateway | 3m CPU, 82 MiB | 448m CPU, 84 MiB | 100m CPU, 192 MiB | 500m CPU, 384 MiB |

The table takes the highest value across the workload's replicas for each measurement. The HPA target was 75% of the requested CPU and the gateway scaled from two to five replicas. See [the earlier kind agent validation](../RS_agent-kind-validation.txt) and [the Windows hosted Discover run](../RS_agent-local-run.txt) for model and agent resource measurements.
