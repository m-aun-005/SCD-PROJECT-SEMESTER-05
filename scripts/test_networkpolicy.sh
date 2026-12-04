#!/usr/bin/env bash
# NetworkPolicy proof (Guide §9.3): a non-M5 pod must NOT reach the internet, the M5 tools pod must.
set -uo pipefail
NS="${1:-idea-validator}"
URL="${URL:-https://example.com}"
probe() {
  kubectl exec -n "$NS" "deploy/$1" -- python -c "
import urllib.request, sys
try:
    urllib.request.urlopen('$URL', timeout=5); print('REACHED $URL'); sys.exit(0)
except Exception as exc:
    print('BLOCKED:', type(exc).__name__, exc); sys.exit(1)"
}
echo "--- from gateway (not M5): expected BLOCKED"
if probe gateway; then echo "FAIL: gateway reached the internet"; gw=1; else echo "PASS"; gw=0; fi
echo "--- from tools (M5): expected REACHED"
if probe tools; then echo "PASS"; tl=0; else echo "FAIL: tools could not reach the internet"; tl=1; fi
exit $((gw + tl))
