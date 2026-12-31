"""Evaluation results, read from the platform's API.

Runs are cached for each application until its evaluation status changes.

A series is the scores of one run under one score name. Its id is
<application>/<first 12 characters of the run key>/<score name>.
"""

import asyncio

from dataclasses import dataclass

import httpx


class Unavailable(Exception):
    """The platform cannot supply the results."""


@dataclass
class Series:
    application: str
    run: dict
    score: str

    @property
    def id(self) -> str:
        return f"{self.application}/{self.run['key'][:12]}/{self.score}"

    @property
    def dataset(self) -> dict:
        return self.run.get("dataset", {})

    @property
    def models(self) -> str:
        return label(self.run.get("models", {}))

    @property
    def rows(self) -> dict[str, dict]:
        """Rows by id."""
        return {row["id"]: row for row in self.run["rows"]}

    @property
    def values(self) -> dict[str, float]:
        """Scores by row id. Rows with errors have none."""
        return {
            row["id"]: float(row["scores"][self.score]) for row in self.run["rows"]
            if row["error"] is None and row["scores"].get(self.score) is not None
        }


def label(models: dict) -> str:
    """Return the names of a run's models, with their aliases when there are several.

    Returns "none" for an application without models.
    """
    names = {alias: m["name"] if isinstance(m, dict) else m for alias, m in models.items()}
    if not names:
        return "none"
    if len(names) == 1:
        return next(iter(names.values()))
    return ", ".join(f"{alias}={name}" for alias, name in sorted(names.items()))


def series_of(application: str, runs: list[dict]) -> list[Series]:
    found = []
    for run in runs:
        names = dict.fromkeys(name for row in run["rows"] for name in row["scores"] or {})
        found += [Series(application, run, name) for name in names]
    return found


class Source:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.cache: dict[str, tuple[list, list]] = {}
        self.lock = asyncio.Lock()

    async def get(self, path: str, **query) -> httpx.Response:
        try:
            return await self.client.get(path, params=query)
        except httpx.TransportError as e:
            raise Unavailable(f"the platform is not answering: {type(e).__name__}") from None

    async def json(self, path: str, **query):
        """Return the document at a path, or None when the platform has none."""
        response = await self.get(path, **query)

        if response.status_code == 404:
            # The platform's own 404 has a message. An unknown route has not.
            if "message" in response.json():
                return None
            raise Unavailable("the platform has no evaluation routes: marigold 0.9.4 or later is required")
        if response.is_error:
            raise Unavailable(f"the platform returned HTTP {response.status_code} for {path}")
        return response.json()

    async def status(self) -> dict[str, list[dict]]:
        """Return the evaluation status of each application that has evaluations."""
        names = [application["name"] for application in await self.json("/apps") or []]
        found = await asyncio.gather(*(self.json(f"/apps/{name}/evals") for name in names))
        return {name: runs for name, runs in zip(names, found) if runs}

    async def series(self) -> dict[str, Series]:
        """Return every series on the host, by id."""
        async with self.lock:
            status = await self.status()

            for name in set(self.cache) - set(status):
                del self.cache[name]

            for name, runs in status.items():
                if name not in self.cache or self.cache[name][0] != runs:
                    document = await self.json(f"/apps/{name}/evals/export", format="json")
                    self.cache[name] = (runs, series_of(name, document["runs"] if document else []))

            return {s.id: s for _, found in self.cache.values() for s in found}
