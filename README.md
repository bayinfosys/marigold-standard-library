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

## What belongs here

An application that others would otherwise each write for themselves. It
depends on the platform's published API alone, and says in its
docstrings what a model needs to know to use it.

## Tests

```sh
pip install -r tests/requirements.txt
pytest
```

They run each application's own HTTP API against a stand-in for the
platform, and need no Marigold, containers or models. They sit outside
the applications' folders, so they are not part of what is installed.

## Publishing

Every push runs the tests and builds the registry. A `v*` tag publishes
it. See [Publishing](https://marigold.run/docs/publishing.html).
