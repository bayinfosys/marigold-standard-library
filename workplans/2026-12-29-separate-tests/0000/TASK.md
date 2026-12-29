# Python tests and SQL tests

Effects:

- `tests/python.sh` tests the Python with rows fixed by each test
- `tests/sql.sh` tests the SQL against Postgres
- `wp` runs the first on each patch, the second before a merge, and both
  before a publish or a release; GitHub runs both

Change: refactor
Audience: developers
