#!/usr/bin/env bash
# Notifies the roundtable hub that a seat's context was compacted.
# Fails open with exit status 0 so hook errors never block a harness turn.

set -u

seat="${1:-${ROUNDTABLE_SEAT:-}}"
hub_url="${2:-${ROUNDTABLE_HUB_URL:-http://127.0.0.1:8765}}"

if [ -z "$seat" ]; then
    exit 0
fi

payload="$(python3 -c 'import json, sys; print(json.dumps({"seat": sys.argv[1]}))' "$seat" 2>/dev/null)" || exit 0
curl -fsS --max-time 3 \
    -X POST \
    -H 'Content-Type: application/json' \
    -d "$payload" \
    "${hub_url%/}/compacted" >/dev/null 2>&1 || true

exit 0
