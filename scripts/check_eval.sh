#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="${1:-idea-validator}"
kubectl wait --for=condition=complete job/eval-job -n "${NAMESPACE}" --timeout=300s
kubectl logs job/eval-job -n "${NAMESPACE}"
echo "Nightly evaluation job completed!"
