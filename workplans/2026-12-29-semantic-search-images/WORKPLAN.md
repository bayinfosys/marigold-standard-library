# Workplan 2026-12-29-semantic-search-images: semantic-search images

## Goal

A collection holds images, with or without text, and finds them by what
they show: from a description, or from another image. The tests run by
themselves at each step of a workplan.

## Findings

- Tests of semantic-search were skipped wherever no database was given,
  and `wp` ran none.
- With the usual fusion, an item that has a text and an image beat the
  best match by being second for both. A query's text now counts an
  item's better place of the two.
- A 6 MB image, sent through the platform to an application with
  `database = true`, was stored, embedded by a stand-in model and found.
- marigold has no audio-embedding type, and a type it does not know
  stops models.yaml from loading.

## Decisions

1. `make test` starts Postgres in a container and removes it. Hooks in
   workplans/config.toml run it on each patch, and before a merge, a
   publish and a release.
2. A collection has a model for texts and may have one for images. An
   item keeps a vector for each.
3. An image is stored until it is embedded, so that work survives a
   restart, and is then dropped. Its hash stays.
4. An update that brings no image keeps the one that was there, since
   the caller cannot get it back from here to send again.
5. The schema brings a database made by an earlier version up to date
   when the application starts.
6. CLAP is in models.yaml, commented out.

## Tasks

0000  Tests that run by themselves
0001  Images in collections
0002  Tests that need Docker alone
0003  Collections can be updated

## Dropped
