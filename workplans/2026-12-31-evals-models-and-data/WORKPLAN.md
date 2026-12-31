# Workplan 2026-12-31-evals-models-and-data: evals models and data

## Goal

Evaluate semantic-search with four models on four datasets.

## Findings

- [evals.aliases] selects the models. A model in models.yaml alone is not
  evaluated.
- The sha256 of each BEIR file is from TensorFlow Datasets
  (beir/checksums.tsv). Its value for scifact.zip equals the one in use.

## Decisions

1. Models: bge-base-en-v1.5 and Qwen3-Embedding-0.6B are added.
2. Datasets: nfcorpus, scidocs and fiqa are added, by url.
3. No change to the code. The query instruction that the two models
   recommend is not sent. Its effect is to be measured separately.
4. Not included: arguana, whose queries are also documents, which the
   score would have to exclude; trec-covid, for its size.

## Tasks

0000  Two models and three datasets

## Dropped
