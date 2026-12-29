# Tests that need Docker alone

Effects:

- `tests/run.sh` takes the place of `make test`, and runs the tests in a
  container as well as their database, so no Python is needed
- the containers, their network and their image are removed when it ends,
  fails, is interrupted or is killed; after `kill -9`, when they end by
  themselves, or at the next run
- the hooks and GitHub run the same script

Depends: 0000
Change: fix
Audience: developers
