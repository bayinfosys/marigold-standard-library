#!/usr/bin/env bash
# Tests of each application's SQL, in tests/sql, through its own API and
# against Postgres in a container.
# Arguments go to pytest: tests/sql.sh -k query
exec "$(dirname "${BASH_SOURCE[0]}")/docker.sh" sql "$@"
