# marigold-standard-library

Building blocks for [Marigold](https://github.com/bayinfosys/marigold)
applications, published as a registry at
[stdlib.marigold.run](https://stdlib.marigold.run/).

```sh
marigold registry add https://stdlib.marigold.run/
marigold application install models
marigold application start models
```

Each directory holding a `marigold.toml` is one application. It serves
an HTTP API at `/apps/<name>/api`, and the platform offers its
operations to agents at `/mcp`.

| Application | Does |
|---|---|
| [evals-viewer](evals-viewer/README.md) | shows and compares the evaluation results stored on the host |
| [fetch](fetch/README.md) | gets files from the internet for other applications |
| [models](models/README.md) | lists the host's models, describes them, sends them work and returns the results |
| [semantic-search](semantic-search/README.md) | a database of texts and images, queried by meaning, words and data |
| [sentiment](sentiment/README.md) | classifies a text as negative, neutral or positive |

## What belongs here

An application that others would otherwise each write for themselves. It
depends on the platform's published API alone, and says in its
docstrings what a model needs to know to use it.

## Tests

| Script | Tests | `wp` runs it |
|---|---|---|
| `tests/python.sh` | the Python, in `tests/python`. Each test fixes the rows that SQL would return | on each patch, and before a publish or a release |
| `tests/sql.sh` | the SQL, in `tests/sql`, against Postgres | before a merge, a publish or a release |

Both need Docker and nothing else. They run in containers, which are
removed when the script ends, however it ends. Both use each
application's own HTTP API with a stand-in for the platform, and need no
Marigold and no models. Arguments go to pytest:
`tests/python.sh -k query`.

A change to a `.sql` file is tested by `tests/sql.sh` alone, so run it
by hand while working on one.

`[hooks]` in `workplans/config.toml` says when `wp` runs each. GitHub
runs both on every push.

The tests sit outside the applications' folders, so they are not part of
what is installed.

## Publishing

Every push runs the tests and builds the registry. A `v*` tag publishes
it. See [Publishing](https://marigold.run/docs/publishing.html).
