#!/usr/bin/env bash
# Used by python.sh and sql.sh: runs one service of compose.yaml, in
# containers that are removed however this ends. It needs Docker and
# nothing else.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

compose() {
  docker compose --file compose.yaml --progress quiet --project-name "$@"
}

remove() {
  compose "$1" down --remove-orphans --volumes --rmi local --timeout 1 >/dev/null 2>&1 || true
}

# A run that was killed outright could not tidy up. Its containers have
# ended by themselves, and are removed here.
docker ps --all --filter status=exited --format '{{.Label "com.docker.compose.project"}}' |
  sort -u | while read -r old; do
    case "$old" in stdlib-tests-*) remove "$old" ;; esac
  done

# A name of its own, so that two runs do not meet.
project="stdlib-tests-$$"

# On any way out: the end, a failure, Ctrl-C, a hangup or a kill.
trap 'remove "$project"' EXIT
trap 'exit 130' INT
trap 'exit 129' HUP
trap 'exit 143' TERM

# In the background, since bash answers a signal while it waits and not
# while a command runs.
compose "$project" run --rm --no-TTY "$@" </dev/null &
wait $! && exit

status=$?

# When the SQL tests never ran, the reason is in the database's log.
if [ "$1" = sql ] && [ "$(compose "$project" ps --all --format '{{.Health}}' database)" != healthy ]; then
  compose "$project" logs --tail 20 database >&2
fi

exit "$status"
