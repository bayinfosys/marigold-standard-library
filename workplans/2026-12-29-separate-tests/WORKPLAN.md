# Workplan 2026-12-29-separate-tests: separate tests

## Goal

The Python is tested on each patch, in seconds and without a database.
The SQL is tested against Postgres before each merge. The scripts are
named for what they test.

## Decisions

1. `tests/python.sh` runs `tests/python`, and `tests/sql.sh` runs
   `tests/sql`. Both use `tests/docker.sh`, which starts the containers
   and removes them.
2. The Python tests fix rows at `store.run`, by the statement's name.
   The driver is not replaced.
3. The stand-in for `store.run` loads each statement's file and requires
   every value it names, so a file or a value that is renamed on one
   side alone fails without a database.
4. A wrong statement passes the Python tests and is caught at the merge.
5. A publish, a release and GitHub run both.
6. A SQL test without TEST_DATABASE_URL is an error. It was a skip,
   which looks like a pass.

## Tasks

0000  Python tests and SQL tests
0001  Remove tests/run.sh

## Dropped
