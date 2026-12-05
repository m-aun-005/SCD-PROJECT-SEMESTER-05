#!/usr/bin/env bash
# Build the submission report PDF from docs/report/report.html with headless Chrome.
#
#   scripts/build_report.sh [output.pdf]
#
# Chrome is taken from $CHROME, then google-chrome / chromium on PATH, then (under WSL) the
# Windows install. The PDF keeps real text, internal links and a bookmark outline built from
# the headings, so it can be searched and navigated.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/output/pdf/CS4032-Idea-Validator-Report.pdf}"
WIN_CHROME="/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"

chrome="${CHROME:-}"
if [[ -z "$chrome" ]]; then
  for c in google-chrome google-chrome-stable chromium chromium-browser; do
    if command -v "$c" >/dev/null 2>&1; then chrome="$(command -v "$c")"; break; fi
  done
fi
if [[ -z "$chrome" && -x "$WIN_CHROME" ]]; then chrome="$WIN_CHROME"; fi
if [[ -z "$chrome" ]]; then
  echo "Chrome or Chromium not found; set CHROME=/path/to/chrome" >&2
  exit 1
fi

flags=(--headless=new --disable-gpu --no-pdf-header-footer --generate-pdf-document-outline
       --run-all-compositor-stages-before-draw --virtual-time-budget=10000)
mkdir -p "$(dirname "$OUT")"

if [[ "$chrome" == /mnt/* ]]; then
  # Windows Chrome cannot read the WSL file system reliably: stage the page and images on C:.
  stage="/mnt/c/Users/Public/cs4032-report-build"
  rm -rf "$stage"
  mkdir -p "$stage/docs/report" "$stage/docs/evidence/screenshots"
  cp "$ROOT"/docs/report/report.{html,css} "$stage/docs/report/"
  cp "$ROOT"/docs/evidence/screenshots/*.png "$stage/docs/evidence/screenshots/"
  win_html="$(wslpath -w "$stage/docs/report/report.html")"
  win_pdf="$(wslpath -w "$stage/report.pdf")"
  "$chrome" "${flags[@]}" --print-to-pdf="$win_pdf" "file:///${win_html//\\//}" 2>/dev/null
  cp "$stage/report.pdf" "$OUT"
  rm -rf "$stage"
else
  "$chrome" "${flags[@]}" --print-to-pdf="$OUT" "file://$ROOT/docs/report/report.html"
fi

echo "Wrote $OUT"
