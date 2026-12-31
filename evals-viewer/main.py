"""evals-viewer: evaluation results of the applications on this host.

    main.py      HTTP API and web page
    source.py    results from the platform's API
    stats.py     means, intervals, paired differences
    web/         files of the web page

Read-only. Stores nothing.
"""

import os

from contextlib import asynccontextmanager
from pathlib import Path
from statistics import median
from typing import Annotated, Literal

import httpx

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import stats

from source import Series, Source, Unavailable, label

PLATFORM = os.environ.get("MARIGOLD_API_BASE", "http://localhost:8000")
WEB = Path(__file__).parent / "web"

# Intervals from fewer rows are reported as unreliable.
FEW = 30


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(base_url=PLATFORM, timeout=25) as client:
        app.state.source = Source(client)
        yield


app = FastAPI(title="evals-viewer", lifespan=lifespan)


@app.exception_handler(Unavailable)
async def unavailable(request: Request, error: Unavailable) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": str(error)})


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class Evaluation(BaseModel):
    application: str
    run: str = Field(description="Run identifier.")
    state: str = Field(description="finished, failed, running, stopped or not started.")
    dataset: str | None
    limit: int | None = Field(description="Row limit of the run. Null: all rows.")
    models: str
    rows: int = Field(description="Rows completed.")
    total: int | None = Field(description="Rows in the run. Null: unknown.")
    failed: int = Field(description="Rows that returned an error.")
    problem: str | None = Field(description="Error that ended the run.")
    finished_at: str | None


class Difference(BaseModel):
    reference: str = Field(description="Series id of the reference.")
    pairs: int = Field(description="Rows scored in both series.")
    mean: float | None = Field(description="Mean of (series - reference) over the pairs.")
    low: float | None = Field(description="Lower end of the 95% interval.")
    high: float | None = Field(description="Upper end of the 95% interval.")


class Score(BaseModel):
    series: str = Field(description="Series id, accepted by the other operations.")
    application: str
    dataset: str
    dataset_sha256: str
    limit: int | None
    models: str
    score: str
    state: str
    finished_at: str | None
    rows: int = Field(description="Rows with a score.")
    errors: int = Field(description="Rows that returned an error.")
    mean: float | None
    low: float | None = Field(description="Lower end of the 95% interval of the mean.")
    high: float | None = Field(description="Upper end of the 95% interval of the mean.")
    median_seconds: float | None = Field(description="Median response time.")
    difference: Difference | None = Field(None, description="Difference from the reference models on the same dataset.")


class Bar(BaseModel):
    low: float
    high: float
    rows: int


class Comparison(BaseModel):
    series: str
    models: str
    score: str
    pairs: int = Field(description="Rows scored in both series.")
    unpaired: int = Field(description="Rows scored in one series only.")
    reference_mean: float | None = Field(description="Mean of the reference over the pairs.")
    mean: float | None = Field(description="Mean of the series over the pairs.")
    difference: float | None = Field(description="Mean of (series - reference).")
    low: float | None = Field(description="Lower end of the 95% interval of the difference.")
    high: float | None = Field(description="Upper end of the 95% interval of the difference.")
    higher: int = Field(description="Pairs where the series scored higher.")
    equal: int
    lower: int
    histogram: list[Bar] = Field(description="Pairs by difference. Equal pairs are not included.")
    notices: list[str] = Field(description="Conditions that affect the comparison.")


class Pair(BaseModel):
    id: str
    input: dict | None
    reference: float
    value: float
    difference: float


class Pairs(BaseModel):
    total: int
    items: list[Pair]


class Row(BaseModel):
    id: str
    input: dict | None
    score: float | None
    seconds: float | None
    error: str | None


class Rows(BaseModel):
    total: int
    items: list[Row]


class Result(BaseModel):
    application: str
    run: str
    models: str
    state: str
    scores: dict[str, float | None]
    output: object = None
    seconds: float | None
    error: str | None


class RowResults(BaseModel):
    id: str
    dataset: str
    input: dict | None
    expected: object = None
    results: list[Result]


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

Limit = Annotated[int, Query(ge=1, le=1000, description="Maximum number of items.")]
Offset = Annotated[int, Query(ge=0, description="Items to skip.")]
SeriesId = Annotated[str, Query(description="Series id from read_scores.")]
ReferenceId = Annotated[str, Query(description="Series id of the reference, from read_scores.")]


async def find(*ids: str) -> list[Series]:
    """Return the series with these ids. Raises 404 for an unknown id."""
    known = await app.state.source.series()
    for id in ids:
        if id not in known:
            raise HTTPException(404, f"no series '{id}'")
    return [known[id] for id in ids]


async def find_pair(reference: str, *others: str) -> list[Series]:
    """Return the series. Raises 422 when their datasets differ."""
    first, *rest = found = await find(reference, *others)
    for other in rest:
        if other.dataset.get("sha256") != first.dataset.get("sha256"):
            raise HTTPException(422, f"'{other.id}' and '{first.id}' have different datasets")
    return found


def difference(series: Series, everything: list[Series], models: str) -> Difference | None:
    """Return the difference from the reference models, or None without a counterpart.

    With several runs of the reference models: one with the same row limit
    if any, then a finished one, then the latest.
    """
    candidates = [
        s for s in everything
        if s.models == models and s.score == series.score and s.application == series.application
        and s.dataset.get("sha256") == series.dataset.get("sha256")
    ]
    if not candidates:
        return None

    reference = max(candidates, key=lambda s: (
        s.dataset.get("limit") == series.dataset.get("limit"),
        s.run["state"] == "finished", s.run.get("finished_at") or "", s.id,
    ))

    pairs = stats.subtract(reference.values, series.values)
    return Difference(reference=reference.id, pairs=len(pairs), **vars(stats.interval(list(pairs.values()))))


def as_score(series: Series) -> Score:
    values = list(series.values.values())
    rows = series.run["rows"]
    seconds = [row["seconds"] for row in rows if row["error"] is None and row["seconds"] is not None]

    return Score(
        series=series.id, application=series.application,
        dataset=series.dataset.get("name") or "", dataset_sha256=series.dataset.get("sha256") or "",
        limit=series.dataset.get("limit"), models=series.models, score=series.score,
        state=series.run["state"], finished_at=series.run.get("finished_at"),
        rows=len(values), errors=sum(row["error"] is not None for row in rows),
        median_seconds=median(seconds) if seconds else None,
        **vars(stats.interval(values)),
    )


def notices(reference: Series, other: Series, pairs: int) -> list[str]:
    a, b = reference.run, other.run
    found = []

    if pairs < FEW:
        found.append(f"fewer than {FEW} pairs: the interval is unreliable")
    if a.get("application_digest") != b.get("application_digest"):
        found.append("the application's files differ")
    if a.get("host") != b.get("host"):
        found.append("the hosts differ: hardware, libraries, marigold version or model settings")
    if reference.dataset.get("limit") != other.dataset.get("limit"):
        found.append("the row limits differ")
    if reference.score != other.score:
        found.append("the scores differ")
    for series in (reference, other):
        if series.run["state"] != "finished":
            found.append(f"{series.id} is {series.run['state']}")
    return found


@app.get("/evaluations", tags=["read"])
async def list_evaluations() -> list[Evaluation]:
    """List the evaluations on this host, with progress and failures."""
    return [
        Evaluation(
            application=name, run=run["key"][:12], models=label(run["models"]),
            **{key: run.get(key) for key in ("state", "dataset", "limit", "rows", "total", "failed", "problem", "finished_at")},
        )
        for name, runs in (await app.state.source.status()).items() for run in runs
    ]


@app.get("/scores", tags=["read"])
async def read_scores(
    application: Annotated[str | None, Query(description="Application name.")] = None,
    dataset: Annotated[str | None, Query(description="Dataset name or sha256.")] = None,
    model: Annotated[str | None, Query(description="Model name.")] = None,
    score: Annotated[str | None, Query(description="Score name.")] = None,
    reference: Annotated[str | None, Query(
        description="Models, as given in the models field. Adds the difference from them on the same dataset.",
    )] = None,
) -> list[Score]:
    """Mean score of each evaluation, with a 95% interval.

    A series is one run and one score name. Means of different datasets
    are not comparable: use reference to compare models across datasets.
    """
    everything = list((await app.state.source.series()).values())
    found = []

    for series in everything:
        names = [m["name"] for m in series.run.get("models", {}).values()]
        if (
            application in (None, series.application)
            and dataset in (None, series.dataset.get("name"), series.dataset.get("sha256"))
            and (model is None or model in names)
            and score in (None, series.score)
        ):
            item = as_score(series)
            if reference is not None:
                item.difference = difference(series, everything, reference)
            found.append(item)
    return found


@app.get("/compare", tags=["read"])
async def compare_scores(
    reference: ReferenceId,
    series: Annotated[list[str], Query(min_length=1, max_length=50, description="Series ids to compare with the reference.")],
) -> list[Comparison]:
    """Compare series with a reference, row by row.

    All series must use the same dataset. Rows with errors are excluded.
    """
    first, *others = await find_pair(reference, *series)
    base = first.values
    found = []

    for other in others:
        values = other.values
        pairs = stats.subtract(base, values)
        differences = list(pairs.values())
        mean = stats.interval(differences)
        found.append(Comparison(
            series=other.id, models=other.models, score=other.score,
            pairs=len(pairs), unpaired=len(base.keys() ^ values.keys()),
            reference_mean=stats.interval([base[id] for id in pairs]).mean,
            mean=stats.interval([values[id] for id in pairs]).mean,
            difference=mean.mean, low=mean.low, high=mean.high,
            higher=sum(d > 0 for d in differences),
            equal=sum(d == 0 for d in differences),
            lower=sum(d < 0 for d in differences),
            histogram=stats.histogram(differences), notices=notices(first, other, len(pairs)),
        ))
    return found


@app.get("/differences", tags=["read"])
async def read_differences(
    reference: ReferenceId,
    series: SeriesId,
    show: Annotated[Literal["different", "higher", "lower", "equal"], Query(
        description="Pairs to return: those where the series scored higher, lower or either, or the same.",
    )] = "different",
    low: Annotated[float | None, Query(description="Lower edge of a histogram bar.")] = None,
    high: Annotated[float | None, Query(description="Upper edge of a histogram bar.")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Pairs:
    """Rows of a comparison, largest difference first."""
    first, other = await find_pair(reference, series)
    base, values, rows = first.values, other.values, first.rows
    keep = {
        "different": lambda d: d != 0, "higher": lambda d: d > 0,
        "lower": lambda d: d < 0, "equal": lambda d: d == 0,
    }[show]

    found = [
        (id, d) for id, d in stats.subtract(base, values).items()
        if keep(d) and (low is None or high is None or stats.within(d, low, high))
    ]
    found.sort(key=lambda pair: (-abs(pair[1]), pair[0]))
    return Pairs(total=len(found), items=[
        Pair(id=id, input=rows[id]["input"], reference=base[id], value=values[id], difference=d)
        for id, d in found[offset:offset + limit]
    ])


@app.get("/rows", tags=["read"])
async def read_rows(
    series: SeriesId,
    show: Annotated[Literal["all", "scored", "errors"], Query(description="Rows to return.")] = "all",
    minimum: Annotated[float | None, Query(description="Lowest score.")] = None,
    maximum: Annotated[float | None, Query(description="Highest score.")] = None,
    text: Annotated[str | None, Query(description="Text contained in the id or the input. Not case-sensitive.")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Rows:
    """Rows of one series, lowest score first. Rows with errors precede scored rows."""
    [found] = await find(series)
    values, kept = found.values, []

    for id, row in found.rows.items():
        value = values.get(id)
        if show == "errors" and row["error"] is None or show == "scored" and value is None:
            continue
        if minimum is not None and (value is None or value < minimum):
            continue
        if maximum is not None and (value is None or value > maximum):
            continue
        if text and text.lower() not in f"{id} {row['input']}".lower():
            continue
        kept.append(Row(id=id, input=row["input"], score=value, seconds=row["seconds"], error=row["error"]))

    kept.sort(key=lambda row: (row.score is not None, row.score or 0, row.id))
    return Rows(total=len(kept), items=kept[offset:offset + limit])


@app.get("/row", tags=["read"])
async def read_row(
    series: SeriesId,
    id: Annotated[str, Query(description="Row id.")],
) -> RowResults:
    """One row of a dataset, with the output and scores of every run."""
    [found] = await find(series)
    row = found.rows.get(id)
    if row is None:
        raise HTTPException(404, f"no row '{id}' in '{series}'")

    runs = {
        (s.application, s.run["key"]): s for s in (await app.state.source.series()).values()
        if s.dataset.get("sha256") == found.dataset.get("sha256")
    }
    results = []
    for (application, key), s in runs.items():
        if (other := s.rows.get(id)) is not None:
            results.append(Result(
                application=application, run=key[:12], models=s.models, state=s.run["state"],
                scores=other["scores"] or {}, output=other["output"], seconds=other["seconds"], error=other["error"],
            ))
    return RowResults(
        id=id, dataset=found.dataset.get("name") or "", input=row["input"], expected=row["expected"], results=results,
    )


# ---------------------------------------------------------------------------
# Web page
# ---------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
async def page() -> FileResponse:
    return FileResponse(WEB / "index.html", headers={
        "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                                   "connect-src 'self'; img-src data:",
        "Cache-Control": "no-cache",
    })


class Files(StaticFiles):
    """Static files that browsers revalidate on each use.

    Installed files have a fixed modification time. Without this header,
    browsers keep the files of an earlier version.
    """

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


# Served at /apps/evals-viewer/api/web/.
app.mount("/web", Files(directory=WEB))
