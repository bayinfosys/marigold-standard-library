# Workplan 2026-12-29-semantic-search: semantic-search

## Goal

An application sends texts to a collection, and a person, a program or a
language model finds them by meaning, by words, and by conditions on
their data.

## Findings

Measured on Postgres 16 with pgvector 0.8.1, over 100,000 items of about
80 words and 384 dimensions:

- Nearest ten by meaning, with no vector index: 0.21 s. With three
  conditions: 0.05 s.
- Items holding two rare words: 1.5 ms with Postgres text search, 96 ms
  with `ILIKE '%word%'`, 123 ms with BM25 written in SQL. Three words
  found in almost every item: 0.15 s with text search, 2.0 s with BM25.
- `ILIKE` misses `terminated` for `termination`, and finds `art` in
  `party`.
- Every field with its values: 0.93 s.

Embedding 500 items through the platform, with a stand-in model that
answers at once, took 6.5 s. That is the cost of one job per item, and
comes to about 22 minutes for 100,000.

## Decisions

1. It stores what it is given. Collecting, reading PDFs and splitting
   documents belong to other applications.
2. Keywords are a field of their own in a query, and use Postgres text
   search. BM25 is left out for its time on common words.
3. Conditions become one jsonpath value, so no statement is put together
   from what a caller sends.
4. A collection may name required fields. A condition passes over an
   item without the field, and nothing would say so.
5. Statements are files in sql/ that also run in psql.
6. No vector index yet. An index per collection is worth its size and
   its approximate results at a scale that exact search does not serve.
7. Changing a collection is for programs: only `collections`, `fields`
   and `query` are tools.

## Tasks

0000  The semantic-search application
0001  Tests with a database

## Dropped
