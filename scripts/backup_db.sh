#!/usr/bin/env bash
# Back up the database to ~/backups (gzip), keeping the last 14 days. On a home
# computer (DEPLOY_TARGET=home) the uploaded PDFs live on this disk too, so they
# are archived as well, keeping the last 3. Run nightly by cron (server_setup.sh).
#
# Restore the database into a test database with:
#   gunzip -c ~/backups/sourcelens-<date>.sql.gz | psql "<test database url>"
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck source=scripts/_compose.sh
. scripts/_compose.sh

mkdir -p "$HOME/backups"
day="$(date +%F)"
file="$HOME/backups/sourcelens-$day.sql.gz"

if [ "$(deploy_target)" = "home" ]; then
  compose exec -T db pg_dump -U sourcelens --no-owner --no-privileges sourcelens | gzip > "$file.tmp"
  mv "$file.tmp" "$file"
  files="$HOME/backups/sourcelens-files-$day.tgz"
  compose exec -T api tar czf - -C /data runtime > "$files.tmp"
  mv "$files.tmp" "$files"
  find "$HOME/backups" -name 'sourcelens-files-*.tgz' -mtime +3 -delete
  echo "$(date '+%F %T') files archived: $files ($(du -h "$files" | cut -f1))"
else
  url="$(sed -n 's/^DATABASE_URL=//p' .env | tail -1)"
  url="${url%\"}"; url="${url#\"}"; url="${url%\'}"; url="${url#\'}"
  url="${url/postgresql+psycopg:/postgresql:}"
  if [ -z "$url" ]; then
    echo "$(date '+%F %T') backup skipped: no DATABASE_URL in .env" >&2
    exit 1
  fi
  # pg_dump must be at least the server's version; 17 dumps Supabase's 15 and 17.
  docker run --rm -e PGURL="$url" postgres:17-alpine sh -c 'pg_dump --no-owner --no-privileges "$PGURL"' | gzip > "$file.tmp"
  mv "$file.tmp" "$file"
fi
find "$HOME/backups" -name 'sourcelens-2*.sql.gz' -mtime +14 -delete
echo "$(date '+%F %T') database backup done: $file ($(du -h "$file" | cut -f1))"
