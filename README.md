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
| [models](models/README.md) | lists the host's models, describes them, sends them work and returns the results |
| [semantic-search](semantic-search/README.md) | a database of texts and images, queried by meaning, words and data |

## What belongs here

An application that others would otherwise each write for themselves. It
depends on the platform's published API alone, and says in its
docstrings what a model needs to know to use it.

## Tests

```sh
tests/run.sh
```

It needs Docker. The tests and a Postgres run in containers, which are
removed when the script ends, however it ends. The tests run each
application's own HTTP API against a stand-in for the platform, and need
no Marigold and no models.

`wp` runs them on each patch, and before it merges, publishes or
releases: see `[hooks]` in `workplans/config.toml`. GitHub runs them on
every push.

The tests sit outside the applications' folders, so they are not part of
what is installed.

## Publishing

Every push runs the tests and builds the registry. A `v*` tag publishes
it. See [Publishing](https://marigold.run/docs/publishing.html).
