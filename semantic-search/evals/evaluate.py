"""How semantic-search is evaluated: marigold application evaluate.

Each dataset's documents go in a collection of their own, with the model
under test, which is deleted at the end. Each query is then searched for
in four ways, and every way is scored, so that a table shows which model
suits the data and whether words help it.
"""

import re
import sys
import time

from pathlib import Path

from marigold.evals.fetch import ask
from marigold.evals.loaders import LOADERS, load_beir
from marigold.evals.scoring import find_score

# Items sent in one request; the application takes up to 1000.
BATCH = 500

# Seconds without one more embedding, after which the model is given up.
PATIENCE = 1800


def load_beir_files(dataset, application):
    """Load a BEIR dataset published as separate files.

    url is the address of corpus.jsonl, at a fixed version. The runner has
    downloaded and verified it. queries.jsonl and qrels/<split>.tsv are
    downloaded from beside it on first use, to <sha256>.files/.
    """
    corpus = Path(dataset["path"])
    folder = corpus.with_name(f"{corpus.name}.files")

    for name in ("queries.jsonl", f"qrels/{dataset['split'] or 'test'}.tsv"):
        if not (folder / name).exists():
            ask(application.client, dataset["url"].removesuffix("corpus.jsonl") + name, None, folder / name)

    if not (folder / "corpus.jsonl").exists():
        (folder / "corpus.jsonl").symlink_to(Path("..", corpus.name))

    return load_beir({**dataset, "path": str(folder)})


def load(dataset, application):
    if dataset["format"] == "beir-files":
        return load_beir_files(dataset, application)
    return LOADERS[dataset["format"]](dataset)


def words(text: str) -> str:
    """A question as keywords, any of which may match: few documents have
    every word of one."""
    return " or ".join(word for word in re.findall(r"\w+", text) if word.lower() != "or")


SEARCHES = {
    "meaning+bm25": lambda text: {"text": text, "keywords": words(text), "keywords_ranking": "bm25"},
    "meaning": lambda text: {"text": text},
    "bm25": lambda text: {"keywords": words(text), "keywords_ranking": "bm25"},
    "postgres": lambda text: {"keywords": words(text)},
}


def prepare(documents, dataset, models, application, key):
    """A collection with the dataset's documents, once all are embedded."""
    name = f"evals-{key[:12]}"

    # Left by an evaluation that was killed.
    if name in [collection["name"] for collection in application.call("read_collections")]:
        application.call("delete_collection", collection=name)

    items = [
        {"id": d.id, "text": ". ".join(filter(None, [d.data.get("title"), d.data["text"]]))}
        for d in documents
    ]
    items = [item for item in items if item["text"].strip()]

    application.call(
        "create_collection", name=name, model=models["model"],
        max_characters=max((len(item["text"]) for item in items), default=1),
    )

    try:
        for start in range(0, len(items), BATCH):
            application.call("create_items", collection=name, items=items[start:start + BATCH])
        wait(application, name)
        yield {"collection": name}
    finally:
        application.call("delete_collection", collection=name)


def wait(application, name: str):
    """Until no item waits for its embedding."""
    before, since, shown = None, time.monotonic(), 0.0

    while (stats := application.call("read_collection", collection=name))["waiting"]:
        now = time.monotonic()

        if stats["waiting"] != before:
            before, since = stats["waiting"], now
        elif now - since > PATIENCE:
            raise RuntimeError(f"{stats['waiting']} items wait, with no progress: {stats['problem']}")

        if now - shown > 10:
            shown = now
            print(f"  {stats['ready']} of {stats['items']} documents embedded", file=sys.stderr, flush=True)
        time.sleep(1)

    if stats["failed"]:
        raise RuntimeError(f"{stats['failed']} documents could not be embedded")


def submit(row, application, prepared):
    """{search: the ids it finds, best first}"""
    return {
        name: [
            item["id"]
            for item in application.call("query", **prepared, **search(row.input["text"]))["items"]
        ]
        for name, search in SEARCHES.items()
    }


def score(output, row, dataset):
    return {
        f"{search} {name}": find_score(name)(ids, row.expected)
        for name in dataset["score"]
        for search, ids in output.items()
    }
