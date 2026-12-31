# Workplan 2026-12-31-evals-viewer: evals-viewer

## Goal

An application that shows and compares the evaluation results stored on a
host.

## Findings

- The platform's export contains all required data. No change to marigold
  is required.
- The export routes are on marigold's master and not in v0.9.3. The
  application requires v0.9.4.
- The platform forwards / to the application's page, and every other
  address under api/. Page files are therefore served under api/web/.
- Installed files have a fixed modification time. Browsers then keep the
  files of an earlier version, unless told to revalidate.

## Decisions

1. Files for the browser are in web/. The application serves them.
2. Statistics are computed by the API and drawn by the page. The same
   operations are tools for language models.
3. A series is one run and one score name. Scores of one run can be
   compared with each other.
4. Rows are compared in pairs, on datasets with the same sha256.
5. Grouped by models, charts show the difference from reference models on
   the same dataset. Means of different datasets have no common scale.
6. chart.js is included, for hosts without internet access.
7. No dependency on other applications. stats.py has no imports from the
   application, and can move to a shared application when a second one
   requires it.

## Tasks

0000  API: scores, comparisons and rows
0001  Include chart.js
0002  Web page

## Dropped
