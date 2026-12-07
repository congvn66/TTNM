# Shared by deploy.sh, prune_cache.sh and backup_db.sh (run from the repo root):
# docker compose with this server's files. DEPLOY_TARGET=home in .env adds
# infra/compose/home.yml (Postgres on this computer, a tunnel in front).
# shellcheck shell=bash

deploy_target() {
  sed -n 's/^DEPLOY_TARGET=//p' .env | tail -1
}

compose() {
  local files=(-f infra/compose/prod.yml)
  if [ "$(deploy_target)" = "home" ]; then
    files+=(-f infra/compose/home.yml)
  fi
  docker compose --env-file .env "${files[@]}" "$@"
}
