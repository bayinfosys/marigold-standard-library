# Workplan 2026-12-29-semantic-search-bm25: semantic-search BM25

## Goal

A query chooses how its keyword results are ranked: by Postgres, or by
BM25.

## Findings

- On 100,000 items, Postgres's ranking takes about 1 ms for rare words
  and 0.1 to 0.4 s for words found in most items. BM25 in SQL takes about
  0.1 s and 1 to 3 s.
- The SQL gave the same order as a plain Python BM25 on 120 queries over
  400 random texts.

## Decisions

1. `keywords_ranking` in a query is `postgres`, the default, or `bm25`.
   Each is a statement of its own in sql/.
2. The ranking changes the order and never which items are found, so
   phrases, `or` and `-word` work in both.
3. It belongs to a query and not to a collection, since nothing is stored
   for it. One collection can be tried with both.
4. A text's length is counted in characters. BM25 uses it only as a
   proportion of the average, and counting words would read every item's
   word list.
5. No extension to Postgres is needed.

## Tasks

0000  BM25 as a ranking for keywords

## Dropped
