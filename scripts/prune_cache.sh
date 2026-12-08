#!/usr/bin/env bash
# Delete cached PDFs and readings older than 3 days from the server's disk.
# Only with STORAGE_BACKEND=r2: R2 keeps the originals and the API downloads a
# file again when it needs it (api/object_storage_runtime.py). With local storage
# (a home computer) the cache IS the data, so nothing is deleted.
# Run nightly by cron (server_setup.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=scripts/_compose.sh
. scripts/_compose.sh

if ! grep -qE '^STORAGE_BACKEND=r2' .env; then
  echo "$(date '+%F %T') prune skipped: STORAGE_BACKEND is not r2"
  exit 0
fi
compose exec -T api sh -c '
  for dir in uploads extracted chart-cache; do
    [ -d "/data/runtime/$dir" ] && find "/data/runtime/$dir" -type f -mtime +3 -delete
  done
  du -sh /data/runtime
'
echo "$(date '+%F %T') prune done"
