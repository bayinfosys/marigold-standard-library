# Workplan 2026-12-30-fetch: fetch

## Goal

An application that gets files from the internet for other applications,
so that none has download code of its own.

## Findings

- Marigold as a platform does not download data. An application that
  needs a file would otherwise write its own retries and checks.
- The platform gives an application 30 seconds to begin its answer, and
  30 between two parts of it. It passes the parts on as they arrive.
- Behind the platform's API, a file of 300 MB passed through in 2 seconds
  from a server on the same machine, with the container at 45 MB.

## Decisions

1. One operation, `POST /fetch`, with addresses of the same file and an
   optional sha256. It returns the file and stores nothing.
2. https alone, redirects included. Which addresses may be reached is
   for the host's network to decide.
3. The answer stays one block behind the download. A wrong file is cut
   off before its last block, so an answer that arrives whole is right.
4. An address is tried 3 times when trying again may help. Addresses
   share the 25 seconds before the answer has to begin.
5. It offers no tools. An agent that can ask for any address can send
   out what it has read.
6. The file is an attachment, so that a page from elsewhere is not shown
   as a page of the host.
7. The `fetch` step of marigold.evals moves to this application in a
   workplan of marigold's own.

## Tasks

0000  The fetch application

## Dropped
