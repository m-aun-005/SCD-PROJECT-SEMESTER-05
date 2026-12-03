#!/usr/bin/env bash
set -euo pipefail

TAG="${1:?Usage: push_images.sh <tag> [registry]}"
REGISTRY="${2:-localhost:5000}"

for svc in gateway verdict tools kb analyst scorer critic agentops orchestrator scouts model_server; do
  docker push "${REGISTRY}/${svc}:${TAG}"
done
echo "Pushed all 11 module images with tag ${TAG}"
