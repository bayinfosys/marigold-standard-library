# Workplan 2026-12-29-semantic-search-page: semantic-search page

## Goal

A person can see what is in a collection, and query it, from a web page
that the application serves.

## Decisions

1. The page is one HTML file with no build step. It uses the
   application's own API and nothing else, so what it shows is what the
   API gives to any client.
2. Items are read in order of id, starting after the last id of the page
   before. Items added or deleted meanwhile do not shift the pages.
3. The page reads. It has no controls that create, update or delete.
4. Items hold text from anywhere. The page puts all of it in as text,
   and its Content-Security-Policy allows requests to the application's
   own host alone.
5. The page is left out of the OpenAPI document, so it is not a tool.
6. Images are not shown, since a collection does not keep them. The page
   gives the hash.

## Tasks

0000  A web page for semantic-search

## Dropped
