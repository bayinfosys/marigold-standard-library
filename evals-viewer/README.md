# evals-viewer

Tables, charts and comparisons of the results stored by `marigold
application evaluate`. Read-only. Requires marigold 0.9.4.

## Web page

`http://localhost:8000/apps/evals-viewer/`

| View | Content |
|---|---|
| Evaluations | runs of every application, with progress, failures and problems |
| Scores | mean scores with 95% intervals, grouped by dataset or by models, with filters |
| Compare | differences from a reference, then the rows that differ |
| Rows | rows of one evaluation, with filters by score, error and text |

A row opens with its input, expected answer, and the output and scores of
every run on the dataset. The address of a view contains its selections.

### Scores

| Group by | Panel | Chart |
|---|---|---|
| Dataset | one dataset | mean of each evaluation, highest first |
| Models | one model or combination | difference from the reference models on the same dataset |

Means of different datasets are not comparable. The second chart shows
differences for this reason.

### Compare

1. Select a reference, and one or more scores on the same dataset. Two
   scores of one run can be compared.
2. The overview shows the mean difference with its interval, and the
   number of rows that scored higher, equal and lower.
3. The histogram shows the rows by difference. Select a bar to list its
   rows, largest difference first.

## Operations

| Operation | HTTP | Returns |
|---|---|---|
| list_evaluations | `GET /evaluations` | runs, with progress and failures |
| read_scores | `GET /scores` | mean score of each series |
| compare_scores | `GET /compare` | comparison of series with a reference |
| read_differences | `GET /differences` | rows of a comparison, largest difference first |
| read_rows | `GET /rows` | rows of one series |
| read_row | `GET /row` | one row, with the results of every run |

Routes are under `/apps/evals-viewer/api`, and are documented at
`/apps/evals-viewer/api/docs`. All operations are offered as tools, and
only read.

A series is one run and one score name. Its id is
`<application>/<run>/<score>`.

```sh
A=http://localhost:8000/apps/evals-viewer/api

curl -s "$A/scores?dataset=scifact"
curl -s -G $A/compare \
  --data-urlencode "reference=semantic-search/cd54bfbfc9ef/meaning" \
  --data-urlencode "series=semantic-search/524293038f2c/meaning"
```

## Statistics

- Intervals are 95% confidence intervals of the mean, from the normal
  approximation. They are unreliable below 30 rows.
- Comparisons pair the rows of two series by row id. The interval is of
  the mean of the paired differences.
- Datasets are the same when their sha256 is the same.
- Rows with errors have no score. They are excluded and counted.
- A comparison has a notice when the application's files, the host, the
  row limit or the score name differ, or a run is not finished.

## Limits

- Results are read from the platform's export, which contains every row
  of an application. They are kept in memory until the application's
  evaluation status changes.
- Rows of retrieval datasets contain document ids. The documents' text is
  not stored in the results.

## Files

| Path | Content |
|---|---|
| `main.py` | HTTP API |
| `source.py` | results from the platform |
| `stats.py` | means, intervals, differences |
| `web/` | web page. Includes chart.js 4.6.4 (MIT licence) |
