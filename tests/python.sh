#!/usr/bin/env bash
# Tests of the Python in each application, in tests/python. No database:
# the rows that SQL would return are fixed by each test.
# Arguments go to pytest: tests/python.sh -k query
exec "$(dirname "${BASH_SOURCE[0]}")/docker.sh" python "$@"
