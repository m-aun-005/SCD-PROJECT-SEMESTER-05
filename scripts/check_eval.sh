#!/usr/bin/env bash
# Wait for the nightly eval Job and fail the pipeline if it failed (regression vs baseline).
set -euo pipefail
NAMESPACE="${1:-idea-validator}"
if kubectl wait --for=condition=complete job/eval-job -n "${NAMESPACE}" --timeout=900s; then
  kubectl logs job/eval-job -n "${NAMESPACE}"
  echo "Nightly evaluation passed."
else
  kubectl logs job/eval-job -n "${NAMESPACE}" || true
  echo "Nightly evaluation FAILED (regression or error)."
  exit 1
fi
