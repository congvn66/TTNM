#!/usr/bin/env bash
# Build and (re)start the production stack, then wait until it answers.
#
#   scripts/deploy.sh            deploy the latest origin/main
#   scripts/deploy.sh <ref>      deploy (or roll back to) a branch or commit,
#                                e.g. origin/deploy/live or 3f5c0dc
#
# Works on the cloud server and on a home computer (DEPLOY_TARGET=home in .env).
# Migrations run before the API starts. They do not roll back on their own: check
# before going back past a commit that added one.
set -euo pipefail

# Everything is inside main(), so bash has read the whole script before
# `git checkout` replaces this file with another version.
main() {
  cd "$(dirname "$0")/.."
  if [ ! -f .env ]; then
    echo "Missing .env. Copy .env.production.example (cloud) or .env.home.example (home computer) to .env and fill it in (docs/DEPLOY.md)." >&2
    exit 1
  fi
  local ref="${1:-origin/main}"

  git fetch --quiet origin
  git checkout --quiet --detach "$ref"
  echo "Deploying $(git log --oneline -1)"

  # shellcheck source=scripts/_compose.sh
  . scripts/_compose.sh
  compose build --pull
  compose up -d --remove-orphans

  local address
  address="$(sed -n 's/^WEB_ORIGINS=//p' .env | tail -1)"
  for _ in $(seq 1 60); do
    if compose exec -T api curl -fsS http://127.0.0.1:8000/health/ready >/dev/null 2>&1; then
      echo "Ready: ${address}"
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
