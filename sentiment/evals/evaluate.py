"""Evaluation of sentiment models, with the requests and labels of the application."""

import csv
import io
import zipfile

from inference import read_classifier
from marigold.evals import Row
from marigold.evals.loaders import LOADERS

SST2_LABELS = {"0": "negative", "1": "positive"}


def load_sst2(dataset):
    """Read <split>.tsv from the GLUE archive: sentence, label."""
    with zipfile.ZipFile(dataset["path"]) as archive, archive.open(f"SST-2/{dataset['split']}.tsv") as file:
        lines = csv.DictReader(io.TextIOWrapper(file, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE)
        for number, line in enumerate(lines, 1):
            yield Row(str(number), {"text": line["sentence"].strip()}, SST2_LABELS[line["label"]])


def load(dataset):
    return {**LOADERS, "sst-2": load_sst2}[dataset["format"]](dataset)


def request(record, model):
    return read_classifier(model).request(record.input["text"])


def outputs(rows, model):
    """Yield the label. For a result that is not a sentiment, yield the message, which scores 0."""
    classifier = read_classifier(model)

    for _, result in rows:
        try:
            yield classifier.read(result).label.value
        except ValueError as e:         # includes ValidationError
            yield str(e)
