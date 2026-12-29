# Workplan 2026-12-29-semantic-search-crud: semantic-search as a database

## Goal

semantic-search reads as what it is, a database: its operations, its
statements and its README use create, read, update, delete and query.

## Findings

- marigold's text-embedding and image-embedding handlers both load a
  CLIP model in the layout of `openai/clip-vit-base-patch32`, and give
  vectors of one size. Checked with an untrained model of that kind, so
  what it finds is still to be seen.
- marigold has no model type for audio embedding, and one models.yaml
  entry of an unknown type stops the file being read. CLAP waits.

## Decisions

1. An operation is tagged `read` or `write` in the OpenAPI document. A
   query is a POST that only reads, so the HTTP method cannot say it.
   Nothing acts on the tags yet.
2. CLIP is declared ahead of its use, so that it can be tried through
   the `models` application.

## Tasks

0000  More models
0001  Operations in CRUD terms

## Dropped
