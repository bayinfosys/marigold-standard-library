"""Loader for BEIR datasets published as separate files."""

from pathlib import Path

from marigold.evals.fetch import ask
from marigold.evals.loaders import LOADERS, load_beir


def load_beir_files(dataset, client):
    """Load a BEIR dataset from the address of its corpus.jsonl.

    The runner has downloaded and verified corpus.jsonl. queries.jsonl and
    qrels/<split>.tsv are downloaded from beside it on first use, to
    <sha256>.files/.
    """
    corpus = Path(dataset["path"])
    folder = corpus.with_name(f"{corpus.name}.files")

    for name in ("queries.jsonl", f"qrels/{dataset['split'] or 'test'}.tsv"):
        if not (folder / name).exists():
            ask(client, dataset["url"].removesuffix("corpus.jsonl") + name, None, folder / name)

    if not (folder / "corpus.jsonl").exists():
        (folder / "corpus.jsonl").symlink_to(Path("..", corpus.name))

    return load_beir({**dataset, "path": str(folder)})


def load(dataset, client):
    if dataset["format"] == "beir-files":
        return load_beir_files(dataset, client)
    return LOADERS[dataset["format"]](dataset)
