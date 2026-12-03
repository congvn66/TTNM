#!/usr/bin/env bash
# Build and (re)start the production stack on the server, then wait until it answers.
#
#   scripts/deploy.sh            deploy the latest origin/main
#   scripts/deploy.sh <commit>   deploy (or roll back to) a given commit
#
# Migrations run before the API starts. They do not roll back on their own: check
# before going back past a commit that added one.
set -euo pipefail

# Everything is inside main(), so bash has read the whole script before
# `git checkout` replaces this file with another version.
main() {
  cd "$(dirname "$0")/.."
  if [ ! -f .env ]; then
    echo "Missing .env. Copy .env.production.example to .env and fill it in (docs/DEPLOY.md)." >&2
    exit 1
  fi
  local ref="${1:-origin/main}"

  git fetch --quiet origin
  git checkout --quiet --detach "$ref"
  echo "Deploying $(git log --oneline -1)"

  compose() { docker compose --env-file .env -f infra/compose/prod.yml "$@"; }
  compose build --pull
  compose up -d --remove-orphans

  local domain
  domain="$(sed -n 's/^DOMAIN=//p' .env | tail -1)"
  for _ in $(seq 1 60); do
    if compose exec -T api curl -fsS http://127.0.0.1:8000/health/ready >/dev/null 2>&1; then
      echo "Ready: https://${domain}"
      docker image prune -f >/dev/null
      exit 0
    fi
    sleep 5
  done

  echo "The API did not become ready in 5 minutes." >&2
  compose ps
  compose logs --tail 60 migrate api worker-read caddy
  exit 1
}

main "$@"
