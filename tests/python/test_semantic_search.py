"""semantic-search without its database: what the Python does with the
rows that the statements in sql/ return.

A test fixes those rows by the statement's name, in database.rows, and
sees what was run in database.calls. Whether a statement returns such
rows is for tests/sql to say.
"""

import json
import re
import time
import tomllib

from contextlib import asynccontextmanager

import httpx
import pytest

from fastapi.testclient import TestClient

from conftest import ROOT
from standin import CLIP, Platform, picture

MODEL = "sentence-transformers/all-minilm-l6-v2"
SETTINGS = {
    "name": "c", "model": MODEL, "image_model": None, "language": "english",
    "max_characters": 1000, "required": {},
}
NUMBERS = {
    "items": 0, "ready": 0, "waiting": 0, "failed": 0, "texts": 0, "images": 0,
    "dimensions": None, "image_dimensions": None,
    "content_bytes": 0, "vector_bytes": 0, "index_bytes": 0, "updated_at": None,
}


class Database:
    """Stands in for store.run. rows holds each statement's rows, or a
    function of its values that returns them; any other returns none."""

    def __init__(self, statement):
        self.statement = statement
        self.rows = {"collection_read": [SETTINGS], "collection_read_stats": [NUMBERS]}
        self.calls = []

    @asynccontextmanager
    async def connection(self):
        yield self

    async def connect(self):
        return self.connection()

    async def run(self, connection, name, /, **values):
        # The statement must exist, and be given every value it names.
        needed = set(re.findall(r"%\((\w+)\)s", self.statement(name)))
        assert needed <= set(values), f"{name} is not given {needed - set(values)}"

        if name != "embeddings_read_waiting":       # the background asks all the time
            self.calls.append((name, values))

        rows = self.rows.get(name, [])
        return rows(values) if callable(rows) else rows

    def ran(self, name) -> list[dict]:
        """The values of each run of one statement."""
        return [values for called, values in self.calls if called == name]


@pytest.fixture
def platform():
    return Platform()


@pytest.fixture
def database(load):
    return Database(load("semantic-search", "store").statement)


@pytest.fixture
def client(load, platform, database, monkeypatch):
    main = load("semantic-search")
    store = load("semantic-search", "store")
    embed = load("semantic-search", "embed")

    async def nothing():
        pass

    monkeypatch.setattr(store, "create_schema", nothing)
    monkeypatch.setattr(store, "connect", database.connect)
    monkeypatch.setattr(store, "run", database.run)
    monkeypatch.setattr(embed, "POLL_INTERVAL", 0.01)
    monkeypatch.setattr(embed, "IDLE", 0.02)
    monkeypatch.setattr(embed, "client", lambda: httpx.AsyncClient(
        base_url="http://platform", transport=httpx.MockTransport(platform)
    ))

    with TestClient(main.app) as client:
        yield client


def match(id, **more) -> dict:
    return {"id": id, "text": id, "data": {}, "image_hash": None, **more}


def query(client, **body):
    return client.post("/collections/c/query", json=body)


def ids(answer) -> list[str]:
    assert answer.status_code == 200, answer.text
    return [item["id"] for item in answer.json()["items"]]


# ---------------------------------------------------------------------------
# Conditions
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("data, path", [
    ({}, ""),
    ({"company": "acme"}, '$."company" == "acme"'),
    ({"year": {"gt": 2021, "lte": 2024}}, '$."year" > 2021 && $."year" <= 2024'),
    ({"c": {"in": ["a", "b"]}}, '($."c" == "a" || $."c" == "b")'),
    ({'a" == 1 || $."b': True}, '$."a\\" == 1 || $.\\"b" == true'),
])
def test_conditions(load, data, path):
    assert load("semantic-search", "conditions").jsonpath(data) == path


@pytest.mark.parametrize("data", [
    {"year": {"after": 2021}}, {"year": {}}, {"year": [1]}, {"year": {"in": []}}, {"a": {"gt": {}}},
])
def test_conditions_that_make_no_sense(load, data):
    with pytest.raises(ValueError):
        load("semantic-search", "conditions").jsonpath(data)


# ---------------------------------------------------------------------------
# What the operations say of themselves
# ---------------------------------------------------------------------------

def test_every_operation_is_tagged_and_tools_only_read(load, monkeypatch):
    monkeypatch.setenv("MARIGOLD_APPLICATION_DATABASE_URL", "")
    paths = load("semantic-search").app.openapi()["paths"]
    tags = {
        operation["operationId"]: operation.get("tags")
        for path in paths.values() for operation in path.values()
    }
    assert set(map(tuple, tags.values())) == {("read",), ("write",)}

    manifest = tomllib.loads((ROOT / "semantic-search" / "marigold.toml").read_text())
    for tool in manifest["application"]["endpoint"]["tools"]:
        (tag,) = [t for id, t in tags.items() if id.startswith(tool + "_collections")]
        assert tag == ["read"], tool

# ---------------------------------------------------------------------------
# Collections
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method, path, body", [
    ("GET", "", None), ("PATCH", "", {}), ("DELETE", "", None), ("GET", "/fields", None),
    ("GET", "/items", None), ("GET", "/items/x", None), ("DELETE", "/items/x", None),
    ("POST", "/items", {"items": [{"text": "x"}]}), ("POST", "/query", {}),
])
def test_what_is_not_there(client, database, method, path, body):
    database.rows["collection_read"] = []
    assert client.request(method, f"/collections/c{path}", json=body).status_code == 404


def test_creating_a_collection(client, database):
    database.rows["collection_create"] = [{"name": "c"}]
    answer = client.post("/collections", json={"name": "c", "model": "BAAI/bge-m3"})
    assert (answer.status_code, answer.json()["model"]) == (201, "baai/bge-m3")
    assert database.ran("collection_create")[0]["model"] == "baai/bge-m3"

    database.rows["collection_create"] = []         # the name is taken
    assert client.post("/collections", json={"name": "c"}).status_code == 409


def test_another_model_drops_the_embeddings(client, database):
    answer = client.patch("/collections/c", json={"model": "acme/other"})
    assert (answer.status_code, answer.json()["model"]) == (200, "acme/other")
    assert database.ran("collection_update")[0]["model"] == "acme/other"
    assert database.ran("embeddings_delete") == [{"collection": "c"}]


def test_other_changes_keep_the_embeddings(client, database):
    assert client.patch("/collections/c", json={"model": MODEL, "max_characters": 5}).status_code == 200
    (update,) = database.ran("collection_update")
    assert (update["model"], update["max_characters"]) == (MODEL, 5)
    assert not database.ran("embeddings_delete")


def test_the_image_model_changes_only_while_there_are_no_images(client, database):
    database.rows["collection_read_stats"] = [{**NUMBERS, "images": 1}]
    assert client.patch("/collections/c", json={"image_model": CLIP}).status_code == 409
    assert not database.ran("collection_update")

    database.rows["collection_read_stats"] = [NUMBERS]
    assert client.patch("/collections/c", json={"image_model": CLIP}).status_code == 200


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------

def test_storing_items(client, database):
    items = [{"text": "same"}, {"text": "same"}, {"id": "x", "text": "other", "data": {"year": 1}}]
    answer = client.post("/collections/c/items", json={"items": items})
    assert answer.status_code == 202
    first, second, third = answer.json()["ids"]
    assert first == second and len(first) == 64 and third == "x"
    assert [json.loads(values["data"]) for values in database.ran("item_create")] == [{}, {}, {"year": 1}]


def test_one_bad_item_keeps_all_out(client, database):
    database.rows["collection_read"] = [
        {**SETTINGS, "max_characters": 10, "required": {"company": "string", "year": "number"}}
    ]
    answer = client.post("/collections/c/items", json={"items": [
        {"text": "good", "data": {"company": "acme", "year": 2021}},
        {"text": "far too long", "data": {"company": "acme", "year": "2021"}},
        {"text": "bare"},
    ]})
    assert answer.status_code == 422
    refused = answer.json()["detail"]
    assert [r["item"] for r in refused] == [1, 2]
    assert "split it" in refused[0]["problems"][0]
    assert refused[0]["problems"][1] == "data's 'year' is a string, not a number"
    assert refused[1]["problems"] == ["data has no 'company'", "data has no 'year'"]
    assert not database.ran("item_create")


@pytest.mark.parametrize("body", [
    '{"items": [{"text": "a\\u0000b"}]}',
    '{"items": [{"text": "a", "data": {"k": "\\u0000"}}]}',
    '{"items": [{"text": "a\\ud800"}]}',
    '{"items": [{"text": "a", "data": {"k": NaN}}]}',
    '{"items": []}',
])
def test_what_the_database_cannot_store_is_refused(client, database, body):
    answer = client.post(
        "/collections/c/items", content=body, headers={"content-type": "application/json"}
    )
    assert answer.status_code == 422 and not database.calls


def test_an_image_comes_in_either_form_and_is_known_by_its_hash(client, database):
    database.rows["collection_read"] = [{**SETTINGS, "image_model": CLIP}]
    plain, url = picture("x"), "data:image/png;base64," + picture("x")
    answer = client.post("/collections/c/items", json={"items": [{"image": plain}, {"image": url, "text": "t"}]})
    first, second = answer.json()["ids"]
    assert first == second
    assert [values["image"] for values in database.ran("item_create")] == [plain, plain]


def test_a_collection_without_an_image_model_takes_no_images(client, database):
    answer = client.post("/collections/c/items", json={"items": [{"image": picture("x")}]})
    assert answer.status_code == 422 and "image_model" in answer.text
    assert query(client, image=picture("x")).status_code == 422


@pytest.mark.parametrize("item", [{}, {"image": "not base64!"}, {"image": ""}, {"id": "x", "data": {}}])
def test_an_item_needs_something_to_embed(client, database, item):
    database.rows["collection_read"] = [{**SETTINGS, "image_model": CLIP}]
    assert client.post("/collections/c/items", json={"items": [item]}).status_code == 422


def test_a_page_of_items(client, database):
    stored = {
        "text": "", "data": {}, "image_hash": None, "status": "ready", "error": None,
        "updated_at": "2026-12-29T12:00:00Z",
    }
    database.rows["items_read"] = lambda values: [{"id": str(i), **stored} for i in range(values["limit"])]
    page = client.get("/collections/c/items?limit=3&after=x").json()
    assert ([item["id"] for item in page["items"]], page["next"]) == (["0", "1", "2"], "2")
    assert database.ran("items_read")[0]["after"] == "x"

    database.rows["items_read"] = [{"id": str(i), **stored} for i in range(3)]
    page = client.get("/collections/c/items?limit=3").json()
    assert (len(page["items"]), page["next"]) == (3, None)
    assert client.get("/collections/c/items?limit=0").status_code == 422


# ---------------------------------------------------------------------------
# Embedding in the background
# ---------------------------------------------------------------------------

def waiting(database, *items):
    """Items that wait once, as if storing the answer ended their wait."""
    items = [{"collection": "c", "hash": "h", **item} for item in items]

    def take(values):
        batch, items[:] = items[:], []
        return batch

    database.rows["embeddings_read_waiting"] = take


def stored(database, name) -> dict:
    """The values of the one run of a statement, once it has been made."""
    for _ in range(200):
        if database.ran(name):
            (values,) = database.ran(name)
            return values
        time.sleep(0.01)
    raise AssertionError(f"{name} was not run")


def test_a_text_and_an_image_are_embedded_by_their_own_models(client, database):
    waiting(
        database,
        {"id": "t", "type": "text-embedding", "model": MODEL, "input": "a dog"},
        {"id": "i", "type": "image-embedding", "model": CLIP, "input": picture("a bill")},
    )
    text = stored(database, "embedding_create_text")
    image = stored(database, "embedding_create_image")
    assert (text["id"], text["model"], text["error"]) == ("t", MODEL, "")
    assert json.loads(text["embedding"]) == [0.01, 0, 0, 1, 0]
    assert (image["id"], image["model"]) == ("i", CLIP)
    assert json.loads(image["embedding"]) == [0.01, 0, 0, 0, 1, 0, 0]


def test_what_the_model_cannot_take_is_stored_as_an_error(client, database):
    waiting(database, {"id": "t", "type": "text-embedding", "model": MODEL, "input": "poison"})
    values = stored(database, "embedding_create_text")
    assert (values["embedding"], values["error"]) == ("", "cannot embed this")


def test_a_model_that_will_not_answer_rests(client, database, platform):
    platform.refusing = "acme/broken"
    looks = []

    def take(values):
        looks.append(json.loads(values["resting"]))
        work = {"collection": "c", "id": "t", "hash": "h", "type": "text-embedding", "model": "acme/broken", "input": "x"}
        return [] if looks[-1] else [work]

    database.rows["embeddings_read_waiting"] = take
    database.rows["collection_read"] = [{**SETTINGS, "model": "acme/broken"}]
    database.rows["collection_read_stats"] = [{**NUMBERS, "waiting": 1}]

    for _ in range(200):
        if looks and looks[-1]:
            break
        time.sleep(0.01)

    assert looks[-1] == ["text-embedding acme/broken"]
    assert not database.ran("embedding_create_text")
    assert "did not fit on GPU" in client.get("/collections/c").json()["problem"]


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("body, statements", [
    ({}, ["query_data"]),
    ({"data": {"year": 1}}, ["query_data"]),
    ({"keywords": "x"}, ["query_words"]),
    ({"keywords": "x", "keywords_ranking": "bm25"}, ["query_words_bm25"]),
    ({"text": "x"}, ["query_text", "query_image"]),
    ({"image": picture("x")}, ["query_image"]),
    ({"text": "x", "image": picture("x"), "keywords": "x"},
     ["query_text", "query_image", "query_image", "query_words"]),
])
def test_what_each_part_of_a_query_searches(client, database, body, statements):
    database.rows["collection_read"] = [{**SETTINGS, "image_model": CLIP}]
    assert query(client, **body).status_code == 200
    searches = [(name, values) for name, values in database.calls if name.startswith("query_")]
    assert [name for name, _ in searches] == statements

    conditions = '$."year" == 1' if "data" in body else ""
    assert all(values["conditions"] == conditions for _, values in searches)

    # A text is compared with images in the vectors of the images' model.
    for name, values in searches:
        if "embedding" in values:
            assert len(json.loads(values["embedding"])) == (7 if name == "query_image" else 5)


def test_an_item_high_in_both_lists_comes_first(client, database):
    database.rows["query_text"] = [match("a", distance=0.1), match("both", distance=0.2)]
    database.rows["query_words"] = [match("b"), match("both")]
    answer = query(client, text="x", keywords="x")
    assert ids(answer) == ["both", "a", "b"]
    assert [item["distance"] for item in answer.json()["items"]] == [0.2, 0.1, None]
    assert ids(query(client, text="x", keywords="x", top_k=1)) == ["both"]


def test_an_item_with_a_text_and_an_image_counts_its_better_place(client, database):
    database.rows["collection_read"] = [{**SETTINGS, "image_model": CLIP}]
    database.rows["query_text"] = [match("a", distance=0.1), match("b", distance=0.2)]
    database.rows["query_image"] = [
        match("c", image_distance=0.1), match("b", image_distance=0.2), match("a", image_distance=0.3)
    ]
    answer = query(client, text="x")
    assert ids(answer) == ["a", "c", "b"]       # b is second twice, and stays behind both firsts
    first = answer.json()["items"][0]
    assert (first["distance"], first["image_distance"]) == (0.1, 0.3)


def test_a_bad_condition_says_what_there_is(client, database):
    answer = query(client, data={"year": {"after": 1}})
    assert answer.status_code == 422 and "gte" in answer.json()["detail"]


def test_an_unknown_ranking(client, database):
    assert query(client, keywords="x", keywords_ranking="tfidf").status_code == 422


def test_a_query_whose_model_will_not_answer(client, database, platform):
    platform.refusing = MODEL
    assert query(client, text="x").status_code == 503
    assert query(client, keywords="x").status_code == 200
    platform.refusing = None
    assert query(client, text="poison").status_code == 422


def test_a_model_that_changes_during_a_query(client, database):
    reads = iter([SETTINGS, {**SETTINGS, "model": "acme/other"}])
    database.rows["collection_read"] = lambda values: [next(reads)]
    assert query(client, text="x").status_code == 503
    assert not database.ran("query_text")


# ---------------------------------------------------------------------------
# The web page
# ---------------------------------------------------------------------------

def test_the_web_page(client):
    answer = client.get("/")
    assert answer.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in answer.headers["content-security-policy"]


def test_every_evals_dataset_in_separate_files_names_a_commit():
    """The commit fixes queries.jsonl and qrels/, which have no sha256."""
    datasets = tomllib.loads((ROOT / "semantic-search" / "evals" / "data.toml").read_text())
    urls = [d["url"] for d in datasets.values() if d["format"] == "beir-files"]

    assert urls
    for url in urls:
        assert re.fullmatch(r"https://huggingface\.co/datasets/[\w.-]+/[\w.-]+/resolve/[0-9a-f]{40}/corpus\.jsonl", url)
