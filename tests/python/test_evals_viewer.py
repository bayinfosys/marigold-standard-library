"""The evals-viewer application, against stored results of a stand-in platform."""

import copy
import re

import httpx
import pytest

from fastapi.testclient import TestClient

HOST = {"marigold": "0.9.4", "models": {}}


def row(id, error=None, **scores):
    return {"id": id, "input": {"text": f"question {id}"}, "expected": "yes", "output": None if error else "no",
            "scores": scores, "seconds": 0.5, "usage": None, "error": error}


def run(key, model, rows, dataset="facts", **more):
    return {
        "key": key * 12 + "0" * 52, "state": "finished", "finished_at": "2026-12-31T10:00:00+00:00",
        "application_digest": "d1", "dataset": {"name": dataset, "sha256": dataset * 4},
        "models": {"model": {"type": "text-embedding", "name": model}}, "host": HOST, "rows": rows, **more,
    }


SMALL = run("a", "acme/small", [row("1", m=0.5), row("2", m=0.5), row("3", m=1.0), row("4", m=0.0), row("5", error="lost")])
LARGE = run("b", "acme/large", [row("1", m=1.0), row("2", m=0.0), row("3", m=1.0), row("4", m=0.25), row("5", m=1.0)])
OTHER = run("c", "acme/small", [row("1", m=0.25)], dataset="trivia")


class Platform:
    def __init__(self):
        self.runs = {"search": [SMALL, LARGE, OTHER], "idle": []}
        self.exports = 0
        self.old = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path

        if path == "/apps":
            return httpx.Response(200, json=[{"name": name} for name in self.runs])
        if self.old:
            return httpx.Response(404, json={"detail": "Not Found"})

        runs = self.runs[path.split("/")[2]]
        if path.endswith("/export"):
            self.exports += 1
            return httpx.Response(200, json={"schema": "marigold-evals/1", "runs": runs})
        return httpx.Response(200, json=[{
            "key": r["key"], "state": r["state"], "finished_at": r["finished_at"],
            "dataset": r["dataset"]["name"], "limit": r["dataset"].get("limit"),
            "models": {alias: m["name"] for alias, m in r["models"].items()},
            "rows": len(r["rows"]), "total": 5, "failed": sum(x["error"] is not None for x in r["rows"]),
            "errors": [], "problem": None,
        } for r in runs])


@pytest.fixture
def platform():
    return Platform()


@pytest.fixture
def client(load, platform):
    main = load("evals-viewer")

    with TestClient(main.app) as client:
        main.app.state.source.client = httpx.AsyncClient(
            base_url="http://platform", transport=httpx.MockTransport(platform)
        )
        yield client


def id_of(run, score="m"):
    return f"search/{run['key'][:12]}/{score}"


def test_evaluations(client):
    found = client.get("/evaluations").json()
    assert [(e["application"], e["models"], e["rows"], e["failed"]) for e in found] == [
        ("search", "acme/small", 5, 1), ("search", "acme/large", 5, 0), ("search", "acme/small", 1, 0),
    ]


def test_scores_leave_out_rows_with_errors(client):
    small = client.get("/scores", params={"dataset": "facts", "model": "acme/small"}).json()
    assert [(s["series"], s["rows"], s["errors"], s["mean"]) for s in small] == [(id_of(SMALL), 4, 1, 0.5)]
    assert small[0]["low"] < 0.5 < small[0]["high"]


def test_an_application_without_models(client, platform):
    platform.runs["search"] = [run("f", "", [row("1", m=1.0)], models={})]
    assert client.get("/evaluations").json()[0]["models"] == "none"
    assert client.get("/scores", params={"reference": "none"}).json()[0]["difference"]["pairs"] == 1


def test_a_single_row_has_no_interval(client):
    [score] = client.get("/scores", params={"dataset": "trivia"}).json()
    assert (score["mean"], score["low"], score["high"]) == (0.25, None, None)


def test_difference_from_the_reference_models_is_on_the_same_dataset(client):
    scores = {s["series"]: s for s in client.get("/scores", params={"reference": "acme/large"}).json()}
    difference = scores[id_of(SMALL)]["difference"]

    assert (difference["reference"], difference["pairs"], difference["mean"]) == (id_of(LARGE), 4, -0.0625)
    assert scores[id_of(OTHER)]["difference"] is None


def test_the_reference_run_with_the_same_limit_is_used(client, platform):
    partial = copy.deepcopy(LARGE)
    partial.update(key="e" * 64, rows=partial["rows"][:2])
    partial["dataset"]["limit"] = 2
    platform.runs["search"].append(partial)

    scores = {s["series"]: s for s in client.get("/scores", params={"reference": "acme/large"}).json()}
    assert scores[id_of(partial)]["difference"]["reference"] == id_of(partial)
    assert scores[id_of(SMALL)]["difference"]["reference"] == id_of(LARGE)

    scores = {s["series"]: s for s in client.get("/scores", params={"reference": "acme/small"}).json()}
    assert scores[id_of(partial)]["difference"]["pairs"] == 2


def test_compare(client):
    [c] = client.get("/compare", params={"reference": id_of(SMALL), "series": id_of(LARGE)}).json()

    assert (c["pairs"], c["unpaired"]) == (4, 1)
    assert (c["higher"], c["equal"], c["lower"]) == (2, 1, 1)
    assert (c["reference_mean"], c["mean"], c["difference"]) == (0.5, 0.5625, 0.0625)
    assert sum(bar["rows"] for bar in c["histogram"]) == 3
    assert c["notices"] == ["fewer than 30 pairs: the interval is unreliable"]


def test_compare_reports_other_conditions(client, platform):
    changed = copy.deepcopy(LARGE)
    changed.update(state="stopped", application_digest="d2", host={"marigold": "0.9.5"})
    changed["dataset"]["limit"] = 5
    platform.runs["search"][1] = changed

    [c] = client.get("/compare", params={"reference": id_of(SMALL), "series": id_of(LARGE)}).json()
    assert len(c["notices"]) == 5


def test_different_datasets_are_not_compared(client):
    answer = client.get("/compare", params={"reference": id_of(SMALL), "series": id_of(OTHER)})
    assert answer.status_code == 422


def test_each_bar_selects_its_own_rows(client):
    both = {"reference": id_of(SMALL), "series": id_of(LARGE)}
    [c] = client.get("/compare", params=both).json()

    listed = []
    for bar in c["histogram"]:
        found = client.get("/differences", params={**both, "low": bar["low"], "high": bar["high"]}).json()
        assert found["total"] == bar["rows"]
        listed += [item["id"] for item in found["items"]]
    assert sorted(listed) == ["1", "2", "4"]


def test_differences_are_largest_first(client):
    both = {"reference": id_of(SMALL), "series": id_of(LARGE)}
    found = client.get("/differences", params=both).json()
    assert [(i["id"], i["difference"]) for i in found["items"]] == [("1", 0.5), ("2", -0.5), ("4", 0.25)]

    assert client.get("/differences", params={**both, "show": "equal"}).json()["items"][0]["id"] == "3"
    assert client.get("/differences", params={**both, "limit": 1, "offset": 2}).json()["items"][0]["id"] == "4"


def test_floating_point_error_is_no_difference(load):
    stats = load("evals-viewer", "stats")
    assert stats.subtract({"1": 0.3}, {"1": 0.1 + 0.2}) == {"1": 0.0}


def test_rows(client):
    def ids(**filters):
        return [r["id"] for r in client.get("/rows", params={"series": id_of(SMALL), **filters}).json()["items"]]

    assert ids() == ["5", "4", "1", "2", "3"]
    assert ids(show="errors") == ["5"]
    assert ids(minimum=0.5, maximum=0.5) == ["1", "2"]
    assert ids(text="QUESTION 3") == ["3"]


def test_row_has_every_run_on_its_dataset(client):
    found = client.get("/row", params={"series": id_of(SMALL), "id": "5"}).json()
    assert [(r["models"], r["scores"], r["error"]) for r in found["results"]] == [
        ("acme/small", {}, "lost"), ("acme/large", {"m": 1.0}, None),
    ]


@pytest.mark.parametrize("path, query", [
    ("/rows", {"series": "search/none/m"}),
    ("/row", {"series": id_of(SMALL), "id": "none"}),
])
def test_unknown(client, path, query):
    assert client.get(path, params=query).status_code == 404


def test_the_export_is_read_again_when_the_status_changes(client, platform):
    client.get("/scores")
    client.get("/scores")
    assert platform.exports == 1

    platform.runs["search"] = [SMALL]
    assert len(client.get("/scores").json()) == 1
    assert platform.exports == 2


def test_an_old_platform(client, platform):
    platform.old = True
    answer = client.get("/scores")
    assert (answer.status_code, "0.9.4" in answer.json()["detail"]) == (502, True)


def test_the_page_loads_its_files_from_the_application(client):
    page = client.get("/")
    addresses = re.findall(r'(?:src|href)="(api/[^"]+)"', page.text)

    assert "script-src 'self'" in page.headers["content-security-policy"]
    assert len(addresses) == 3
    for address in addresses:
        answer = client.get("/" + address.removeprefix("api/"))
        assert (answer.status_code, answer.headers["cache-control"]) == (200, "no-cache")


def test_every_operation_reads(client):
    paths = client.get("/openapi.json").json()["paths"]
    operations = [(method, o["tags"]) for path in paths.values() for method, o in path.items()]
    assert operations == [("get", ["read"])] * 6
