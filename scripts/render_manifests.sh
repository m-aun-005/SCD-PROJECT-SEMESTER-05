#!/usr/bin/env bash
# Copy k8s/*.yaml to OUT_DIR with every placeholder image `registry/<svc>:abc1234` replaced by
# `<REGISTRY>/<svc>:<TAG>`. Used by deploy_minikube.sh and the Jenkinsfile.
#   scripts/render_manifests.sh <registry> <tag> <out_dir>
set -euo pipefail
REGISTRY="${1:?registry, e.g. local or docker.io/youruser}"
TAG="${2:?image tag, e.g. the short commit SHA}"
OUT_DIR="${3:?output directory}"
ROOT="$(git rev-parse --show-toplevel)"
mkdir -p "$OUT_DIR"
for f in "$ROOT"/k8s/*.yaml; do
  sed -e "s#registry/\([a-z_]*\):abc1234#${REGISTRY}/\1:${TAG}#g" "$f" > "$OUT_DIR/$(basename "$f")"
done
echo "Rendered manifests to $OUT_DIR with images ${REGISTRY}/<service>:${TAG}"
