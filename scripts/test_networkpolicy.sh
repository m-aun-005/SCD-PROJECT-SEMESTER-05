#!/usr/bin/env bash
# NetworkPolicy proof (Guide §9.3): a non-M5 pod must NOT reach the internet, the M5 tools pod must.
set -uo pipefail
NS="${1:-idea-validator}"
URL="${URL:-https://example.com}"
probe() {
  kubectl exec -n "$NS" "deploy/$1" -- python -c '
import sys
import urllib.error
import urllib.request

url = sys.argv[1]
try:
    with urllib.request.urlopen(url, timeout=5):
        print("REACHED", url)
except urllib.error.HTTPError as exc:
    print("REACHED", url, "HTTP", exc.code)
except (urllib.error.URLError, TimeoutError) as exc:
    print("BLOCKED:", type(exc).__name__, exc)
' "$URL"
}

check() {
  local workload="$1" expected="$2" result
  echo "--- from $workload: expected $expected"
  if ! result=$(probe "$workload"); then
    echo "FAIL: could not execute probe in $workload"
    return 1
  fi
  printf '%s\n' "$result"
  if [[ "$result" == "$expected"* ]]; then
    echo "PASS"
  else
    echo "FAIL: $workload did not report $expected"
    return 1
  fi
}

failed=0
check gateway BLOCKED || failed=1
check tools REACHED || failed=1
exit "$failed"
