#!/bin/sh
set -eu
api_url="${API_BASE_URL:-/api}"
# Limit the setting to a path or an HTTP(S) URL safe to write as a JavaScript string.
case "$api_url" in
  //*) echo "API_BASE_URL must be a same-origin path or an HTTP(S) URL" >&2; exit 1 ;;
  /*|http://*|https://*) ;;
  *) echo "API_BASE_URL must be a same-origin path or an HTTP(S) URL" >&2; exit 1 ;;
esac
case "$api_url" in
  *[!a-zA-Z0-9./:_-]*) echo "API_BASE_URL contains unsupported characters" >&2; exit 1 ;;
esac
printf 'window.API_BASE_URL = "%s";\n' "$api_url" > /tmp/idea-validator-config.js
exec nginx -g 'daemon off;'
