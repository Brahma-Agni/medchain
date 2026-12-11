#!/bin/sh
set -eu

api_base_url=${API_BASE_URL:-http://localhost:${API_PORT:-8000}}
web_url=${WEB_URL:-http://localhost:${WEB_PORT:-5173}}
web_origin=${WEB_ORIGIN:-http://localhost:${WEB_PORT:-5173}}

curl --fail --silent --show-error "$api_base_url/health" | grep -q '"status":"ok"'
curl --fail --silent --show-error "$api_base_url/health/ready" | grep -q '"status":"ready"'
curl --fail --silent --show-error -D - -o /dev/null \
  -H "Origin: $web_origin" "$api_base_url/health/ready" \
  | grep -qi "access-control-allow-origin: $web_origin"
curl --fail --silent --show-error "$web_url/" | grep -qi 'id="root"'

echo "MedChain Phase 1 smoke checks passed."
