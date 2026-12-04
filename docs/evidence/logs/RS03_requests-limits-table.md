# Initial requests and limits measurements

The `scd-demo` kind cluster served 1,061 successful requests through the Ingress over 36 seconds. Four clients requested `/` and four requested `/api/health`. The table uses the largest value across the replicas for each metric. [Idle sample](RS01_top-idle.txt) · [Load sample](RS02_top-under-load.txt) · [HPA sample](RS04_hpa.txt)

| Workload | Idle CPU and memory | Load CPU and memory | Configured request | Configured limit |
|---|---|---|---|---|
| UI | 1m, 7Mi | 4m, 8Mi | 50m, 64Mi | 150m, 128Mi |
| Gateway | 6m, 96Mi | 101m, 97Mi | 100m, 192Mi | 500m, 384Mi |

The UI request uses the deployment guide's minimums. The gateway CPU reached its starting request during this sample, and the HPA subsequently scaled the deployment from two to five replicas. Roughly 150m to 160m is a candidate request to check against a longer mixed workload and HPA behavior. Keep the current gateway settings while that check is pending.

The full sizing run still needs Discover, agent-led Validate, and the ready model server. Record those measurements before changing CPU and memory requests for the backend agents and data services.
