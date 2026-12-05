#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="${1:-idea-validator}"
kubectl get pods -n "${NAMESPACE}"
kubectl exec -n "${NAMESPACE}" deploy/gateway -- python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/health').read().decode())"
kubectl exec -n "${NAMESPACE}" deploy/verdict -- python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8001/health').read().decode())"
kubectl exec -n "${NAMESPACE}" deploy/orchestrator -- python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8002/ready').read().decode())"
kubectl exec -n "${NAMESPACE}" deploy/ideation -- python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8011/ready').read().decode())"
kubectl exec -n "${NAMESPACE}" deploy/validators -- python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8012/ready').read().decode())"
kubectl exec -n "${NAMESPACE}" deploy/ui -- wget -qO- http://127.0.0.1:8080/ready
kubectl exec -n "${NAMESPACE}" deploy/ui -- wget -qO- http://127.0.0.1:8080/config.js
echo "Smoke tests passed!"
