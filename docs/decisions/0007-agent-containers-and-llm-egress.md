# ADR-0007: Idea agents and scorers get their own containers; hosted model calls leave through M5

- **Title**: Run M8 and M9 as separate services, and send hosted LLM calls through the tool layer
- **Status**: Accepted
- **Context**: Project.pdf asks for one container per module, but M8 (idea agents) and M9 (scorers) ran inside the orchestrator process. A second problem was found while splitting them: the NetworkPolicy lets only M5 reach the internet, so the orchestrator could not reach the hosted model in the cluster.
- **Options**:
  1. Keep M8 and M9 inside the orchestrator and say so in the report.
  2. Separate services, each with its own internet egress rule for the model provider.
  3. Separate services with no internet egress; M5 forwards model calls to one configured provider.
- **Decision**: Option 3. `services/ideation` (port 8011) and `services/validators` (port 8012) are separate Deployments, called over HTTP when `SERVICE_MODE=http`. `LLM_BASE_URL` points to `http://tools:8003/llm`, and M5 forwards only `POST /llm/chat/completions` to `LLM_UPSTREAM_BASE_URL` (`services/tools/llm_proxy.py`). The caller cannot choose the destination.
- **Why**: The "only M5 reaches the internet" rule stays true, and the policy needs no provider IP ranges, which change.
- **Cost**: One more network hop per model call; M5 now sees the API key header in transit (it does not store or log it) and is needed for hosted scoring to work; two more pods use cluster memory.
- **Checked**: The built images ran together in Docker with the ConfigMap values, a stand-in model, and a network where only the tools container could reach it; all flows passed. A local run of the separate services also sent real Groq calls through the proxy successfully. A reduced Minikube deployment with Calico confirmed the rule: only the tools pod reached the provider's host. The full deployment (model_server, Ingress, autoscaler) is not yet re-checked.
- **AI use**: The AI assistant designed and implemented the split, the proxy and the tests. Member review pending.
