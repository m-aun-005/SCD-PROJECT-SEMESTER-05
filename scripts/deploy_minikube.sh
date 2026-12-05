#!/usr/bin/env bash
# Build every image inside minikube and deploy the whole system to the idea-validator namespace.
#
#   ./scripts/deploy_minikube.sh                 # build + deploy (first run ~20-40 min)
#   SKIP_BUILD=1 ./scripts/deploy_minikube.sh    # redeploy already-built images
#   SKIP_MODEL_SERVER=1 ./scripts/deploy_minikube.sh   # skip the slow llama.cpp image
#
# Needs: minikube running, the namespace and the app-secrets Secret created (deployment guide).
set -euo pipefail
NS=idea-validator
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
TAG="${TAG:-$(git rev-parse --short HEAD)}"
REGISTRY="${REGISTRY:-local}"
SERVICES="gateway verdict tools kb analyst scorer critic agentops orchestrator ideation validators scouts ui"

for cmd in minikube kubectl docker git; do
  command -v "$cmd" >/dev/null || { echo "Missing tool: $cmd"; exit 1; }
done
minikube status >/dev/null || { echo "minikube is not running: run 'minikube start' first"; exit 1; }

kubectl apply -f k8s/00-namespace.yaml
if ! kubectl get secret app-secrets -n "$NS" >/dev/null 2>&1; then
  echo "The app-secrets Secret is missing. Create it first (deployment guide, step 4.2)."; exit 1
fi

if [ "${SKIP_BUILD:-0}" != "1" ]; then
  eval "$(minikube docker-env --shell bash)"   # build straight into the cluster's Docker, no push needed
  for svc in $SERVICES; do
    echo "=== building $svc ($REGISTRY/$svc:$TAG)"
    docker build -f "services/$svc/Dockerfile" -t "$REGISTRY/$svc:$TAG" .
  done
  if [ "${SKIP_MODEL_SERVER:-0}" != "1" ]; then
    echo "=== building model_server (compiles llama.cpp, slow the first time)"
    docker build -f services/model_server/Dockerfile -t "$REGISTRY/model_server:$TAG" .
  fi
  eval "$(minikube docker-env --unset --shell bash)"
fi

OUT="$(mktemp -d)"
scripts/render_manifests.sh "$REGISTRY" "$TAG" "$OUT"

echo "=== config, secrets check, data stores"
kubectl apply -f "$OUT/01-configmap.yaml"
kubectl apply -f "$OUT/03-postgres-redis-qdrant.yaml"
kubectl rollout status statefulset/postgres -n "$NS" --timeout=300s
kubectl rollout status statefulset/qdrant -n "$NS" --timeout=300s

echo "=== database migration and knowledge-base snapshot"
kubectl delete job db-migrate kb-seed -n "$NS" --ignore-not-found
kubectl apply -f "$OUT/09-setup-jobs.yaml"
kubectl wait --for=condition=complete job/db-migrate -n "$NS" --timeout=300s
kubectl wait --for=condition=complete job/kb-seed -n "$NS" --timeout=600s
kubectl logs job/kb-seed -n "$NS" | tail -1

echo "=== services, network policy, ingress, scouts, model"
kubectl apply -f "$OUT/04-services-deployments.yaml"
# Jobs cannot be updated in place; the import re-runs quickly and skips a model that is present
kubectl delete job model-import -n "$NS" --ignore-not-found
kubectl apply -f "$OUT/08-orchestrator-analyst-model.yaml"
kubectl apply -f "$OUT/05-scout-cronjobs.yaml"
kubectl apply -f "$OUT/06-networkpolicy.yaml"
kubectl apply -f "$OUT/11-ui.yaml"
kubectl apply -f "$OUT/07-ingress.yaml"
if [ "${SKIP_MODEL_SERVER:-0}" = "1" ]; then
  kubectl scale deploy/model-server -n "$NS" --replicas=0
fi

for dep in gateway verdict tools kb analyst scorer critic agentops orchestrator ideation validators ui; do
  kubectl rollout status "deploy/$dep" -n "$NS" --timeout=300s
done
if [ "${SKIP_MODEL_SERVER:-0}" != "1" ]; then
  kubectl wait --for=condition=complete job/model-import -n "$NS" --timeout=900s
  kubectl rollout status deploy/model-server -n "$NS" --timeout=300s
fi
kubectl get pods -n "$NS"
echo "Deployed tag $TAG. Next: ./scripts/smoke_test.sh and ./scripts/test_networkpolicy.sh"
