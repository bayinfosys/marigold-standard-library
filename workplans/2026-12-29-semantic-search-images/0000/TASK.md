# Tests that run by themselves

Effects:

- `make test` runs every test, with Postgres in a container
- `wp` runs it after a patch is applied, and before a merge, a publish
  and a release

Depends: none
Change: feat
Audience: developers
