# Workplan 2027-01-02-search-evals-models: search evals models

## Goal

The evaluation of semantic-search measures its embedding models, through their queues.

## Findings

- evaluate.py loaded documents into a collection, waited for the embeddings and queried the application in four ways.
- The steps prepare and submit are removed in marigold.

## Decisions

1. Requires the marigold workplan evals-models.
2. The score is by meaning only. bm25 and postgres do not use the model. meaning+bm25 measures the application.
3. evaluate.py keeps the loader for the files on Hugging Face.
4. Title and text are separated by a space, as in the published MTEB scores. They were separated by a full stop and a space.

## Tasks

0000  Evaluate the embedding models of semantic-search

## Dropped
