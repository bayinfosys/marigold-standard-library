# Workplan 2026-12-31-search-data-sources: search data sources

## Goal

The datasets of semantic-search download from Hugging Face through the fetch application, from the addresses in its data.toml.

## Findings

- nfcorpus, scidocs and fiqa name public.ukp.informatik.tu-darmstadt.de, which some internet providers block.
- mteb/nfcorpus, mteb/scidocs and mteb/fiqa on Hugging Face hold corpus.jsonl, queries.jsonl and qrels/test.tsv as separate files.
- A dataset entry has one url. The format beir reads one archive or folder.
- An application's evaluate.py may replace the load step.

## Decisions

- The format beir-files names corpus.jsonl by url and sha256. The load step in evaluate.py fetches the other files from the same address.
- Each url names a commit, which fixes the content of every file.
- queries.jsonl and qrels have no sha256 check.
- scifact keeps its archive: Hugging Face shows no sha256 for its corpus.jsonl.

## Tasks

0000  Download the search datasets from Hugging Face

## Dropped
