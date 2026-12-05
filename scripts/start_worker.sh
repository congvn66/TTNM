#!/usr/bin/env bash
# Start the background worker (needed only when ASYNC_ANSWER_JOBS=true, Postgres only).
# The runner supervises separate answer/background processes and restarts the
# lane that exits when its current job is cancelled.
set -uo pipefail
. "$(dirname "$0")/_env.sh"
child=""
trap '[ -n "$child" ] && kill -TERM "$child" 2>/dev/null; wait "$child" 2>/dev/null; exit 143' TERM INT
while true; do
  "$PYTHON" -m report_qa.worker.runner "$@" &
  child=$!
  wait "$child"
  code=$?
  [ "$code" -eq 75 ] || exit "$code"
  echo "worker: its job was cancelled; starting again"
done
