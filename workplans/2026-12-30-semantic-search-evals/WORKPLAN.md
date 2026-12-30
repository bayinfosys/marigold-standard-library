# Workplan 2026-12-30-semantic-search-evals: semantic-search evals

## Goal

`marigold application evaluate semantic-search` says which text model
suits the data, and whether searching by words helps it.

## Findings

- marigold 0.9.0 refuses `[aliases]` and `[evals]` in marigold.toml, so
  the registry has to be built with 0.9.1, the first release that has
  them. This is published after that release.
- SciFact's claims are CC BY 4.0 and its abstracts ODC-By 1.0. NFCorpus,
  the other small collection of BEIR, is free for academic use alone.

## Decisions

1. The alias is `model`, the name of the field in the API.
2. The models tried are listed, since models.yaml has CLIP's text side
   as a text-embedding model, which is for finding images.
3. Each query is searched for in four ways, and each has a score of its
   own. The way to search is no model, so it is no alias.
4. A query's words are joined by `or`. Few documents have every word of
   a sentence.
5. The documents go in a collection of their own, deleted at the end and
   when the evaluation is interrupted.
6. The dataset is SciFact alone. Users add their own with `--add-data`.
7. Images are not evaluated.

## Tasks

0000  Evaluate the models of semantic-search
0001  Build with marigold 0.9.1

## Dropped
