#!/usr/bin/env bash
# Push the SHA-tagged module images to the registry (Jenkins "Push" stage).
#   scripts/push_images.sh <tag> <registry> ["svc1 svc2 ..."]
set -euo pipefail
TAG="${1:?Usage: push_images.sh <tag> <registry> [services]}"
REGISTRY="${2:?registry, e.g. docker.io/<user>}"
SERVICES="${3:-gateway verdict tools kb analyst scorer critic agentops orchestrator ideation validators scouts model_server ui}"
for svc in $SERVICES; do
  docker push "${REGISTRY}/${svc}:${TAG}"
done
echo "Pushed $(echo "$SERVICES" | wc -w) images with tag ${TAG} to ${REGISTRY}"
