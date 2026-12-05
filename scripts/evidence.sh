#!/usr/bin/env bash
# Run a command and save its output as evidence, with a header saying when, on which commit
# and exactly what was run. Output: docs/evidence/logs/<NAME>.txt (also printed to the screen).
#   scripts/evidence.sh K801_all-pods-running kubectl get pods -n idea-validator -o wide
set -uo pipefail
NAME="${1:?evidence name, e.g. K801_all-pods-running}"; shift
ROOT="$(git rev-parse --show-toplevel)"
OUT="$ROOT/docs/evidence/logs/$NAME.txt"
mkdir -p "$(dirname "$OUT")"
{
  echo "# $NAME"
  echo "# date:   $(date '+%Y-%m-%d %H:%M:%S %Z')"
  echo "# commit: $(git rev-parse --short HEAD)  by: $(git config user.name)"
  echo "# cmd:    $*"
  echo
  "$@" 2>&1
  status=$?
  echo
  echo "# exit code: $status"
  exit "$status"
} | tee "$OUT"
result=$?
echo "Saved $OUT"
exit "$result"
