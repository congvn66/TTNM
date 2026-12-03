#!/usr/bin/env bash
# Dump the production database to ~/backups (gzip), keeping the last 14 days.
# Run nightly by cron (server_setup.sh). Restore into a test database with:
#   gunzip -c ~/backups/sourcelens-<date>.sql.gz | psql "<test database url>"
set -euo pipefail
cd "$(dirname "$0")/.."

url="$(sed -n 's/^DATABASE_URL=//p' .env | tail -1)"
url="${url%\"}"; url="${url#\"}"; url="${url%\'}"; url="${url#\'}"
url="${url/postgresql+psycopg:/postgresql:}"
if [ -z "$url" ]; then
  echo "$(date -Is) backup skipped: no DATABASE_URL in .env" >&2
  exit 1
fi

mkdir -p "$HOME/backups"
file="$HOME/backups/sourcelens-$(date +%F).sql.gz"
# pg_dump must be at least the server's version; 17 dumps Supabase's 15 and 17.
docker run --rm -e PGURL="$url" postgres:17-alpine sh -c 'pg_dump --no-owner --no-privileges "$PGURL"' | gzip > "$file.tmp"
mv "$file.tmp" "$file"
find "$HOME/backups" -name 'sourcelens-*.sql.gz' -mtime +14 -delete
echo "$(date -Is) backup done: $file ($(du -h "$file" | cut -f1))"
