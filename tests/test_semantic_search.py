"""semantic-search, against Postgres with pgvector and a stand-in for the
platform's API.

TEST_DATABASE_URL names a database to use. Its tables are dropped.
"""

import asyncio
import base64
import json
import os
import time
import tomllib

import httpx
import psycopg
import pytest

from fastapi.testclient import TestClient

from conftest import ROOT

DATABASE = os.environ.get("TEST_DATABASE_URL")
needs_database = pytest.mark.skipif(not DATABASE, reason="TEST_DATABASE_URL is not set")

# Each group is one direction in the stand-in model's vectors, so words
# in a group mean the same to it.
MEANINGS = [("contract", "agreement"), ("end", "termination"), ("dog", "hound"), ("invoice", "bill")]


CLIP = "openai/clip-vit-base-patch32"


def picture(of: str) -> str:
    """An image, to the stand-in model: it sees the words in the bytes."""
    return base64.b64encode(f"picture of {of}".encode()).decode()


class Platform:
    """Takes submissions and answers them on the second look. CLIP's
    vectors are longer than the other models', so that a mix-up fails."""

    def __init__(self):
        self.outputs = {}
        self.looked = set()
        self.refusing = None        # a model that will not answer
        self.submissions = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path

        if request.method == "POST":
            if self.refusing and path.endswith(self.refusing):
                return httpx.Response(409, json={"message": "did not fit on GPU"})

            self.submissions += 1
            text = json.loads(request.content)["input"].lower()
            if "/image-embedding/" in path:
                text = base64.b64decode(json.loads(request.content)["input"]).decode()
            vector = [0.01] + [float(any(w in text for w in words)) for words in MEANINGS]
            vector += [0.0, 0.0] if path.endswith(CLIP) else []
            output = {"status": "complete", "result": {"embedding": vector}}
            if "poison" in text:
                output = {"status": "error", "result": {"error": "cannot embed this"}}
            self.outputs[f"/outputs/{self.submissions}"] = output
            return httpx.Response(200, headers={"location": f"/outputs/{self.submissions}"}, json={})

        if path not in self.looked:
            self.looked.add(path)
            return httpx.Response(202, json={"status": "queued"})
        return httpx.Response(200, json=self.outputs[path])


@pytest.fixture
def platform():
    return Platform()


@pytest.fixture
def start(load, platform, monkeypatch):
    """start() is a client of the running application. Leaving it stops
    the application, and the database keeps what it had."""
    with psycopg.connect(DATABASE, autocommit=True) as connection:
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        connection.execute("DROP TABLE IF EXISTS items, collections")

    monkeypatch.setenv("DATABASE_URL", DATABASE)
    main = load("semantic-search")
    embed = load("semantic-search", "embed")
    monkeypatch.setattr(embed, "POLL_INTERVAL", 0.01)
    monkeypatch.setattr(embed, "IDLE", 0.02)
    monkeypatch.setattr(embed, "RETRY", 0.1)
    monkeypatch.setattr(embed, "client", lambda: httpx.AsyncClient(
        base_url="http://platform", transport=httpx.MockTransport(platform)
    ))
    return lambda: TestClient(main.app)


@pytest.fixture
def client(start):
    with start() as client:
        yield client


def settled(client, collection="c") -> dict:
    """The collection's numbers, once nothing in it is waiting."""
    for _ in range(300):
        stats = client.get(f"/collections/{collection}").json()
        if not stats["waiting"]:
            return stats
        time.sleep(0.02)
    raise AssertionError(f"still waiting: {stats}")


def fill(client, *items, **settings):
    assert client.post("/collections", json={"name": "c", **settings}).status_code == 201
    answer = client.post("/collections/c/items", json={"items": list(items)})
    assert answer.status_code == 202, answer.text
    return answer.json()["ids"]


def found(client, **query) -> list[str]:
    answer = client.post("/collections/c/query", json=query)
    assert answer.status_code == 200, answer.text
    return [item["id"] for item in answer.json()["items"]]


ITEMS = [
    {"id": "a", "text": "The contract with Acme", "data": {"company": "acme", "year": 2020}},
    {"id": "b", "text": "Termination of agreements", "data": {"company": "acme", "year": 2023}},
    {"id": "c", "text": "A hound", "data": {"company": "globex", "year": 2023, "tags": ["pet", "loud"]}},
    {"id": "d/1", "text": "Bill 42-7", "data": {"company": "globex", "signed": "2021-06-30"}},
]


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
    monkeypatch.setenv("DATABASE_URL", "")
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
# Collections and items
# ---------------------------------------------------------------------------

@needs_database
def test_a_collection_from_start_to_finish(client):
    assert client.post("/collections", json={"name": "c"}).status_code == 201
    assert client.post("/collections", json={"name": "c"}).status_code == 409
    assert [c["name"] for c in client.get("/collections").json()] == ["c"]

    client.post("/collections/c/items", json={"items": ITEMS})
    stats = settled(client)
    assert (stats["items"], stats["ready"], stats["failed"], stats["dimensions"]) == (4, 4, 0, 5)
    assert stats["content_bytes"] and stats["vector_bytes"] and stats["index_bytes"]

    assert client.delete("/collections/c").status_code == 204
    assert client.get("/collections/c").status_code == 404
    assert client.post("/collections/c/query", json={}).status_code == 404


@needs_database
def test_an_empty_collection(client):
    client.post("/collections", json={"name": "c"})
    assert client.get("/collections/c").json()["items"] == 0
    assert client.get("/collections/c/fields").json() == []
    assert found(client, text="anything") == []


@needs_database
def test_items_one_by_one(client):
    fill(client, *ITEMS)
    settled(client)
    item = client.get("/collections/c/items/d/1").json()
    assert (item["status"], len(item["content_hash"])) == ("ready", 64)
    assert client.delete("/collections/c/items/d/1").status_code == 204
    assert client.get("/collections/c/items/d/1").status_code == 404


@needs_database
def test_reading_items_a_page_at_a_time(client):
    names = sorted(f"{i}/{i % 3}" for i in range(7))
    fill(client, *({"id": name, "text": "x"} for name in names))

    read, after = [], ""
    while after is not None:
        page = client.get("/collections/c/items", params={"limit": 3, "after": after}).json()
        read.append([item["id"] for item in page["items"]])
        after = page["next"]

    assert [len(ids) for ids in read] == [3, 3, 1] and sum(read, []) == names
    assert client.get("/collections/c/items?limit=7").json()["next"] is None
    assert client.get("/collections/c/items?limit=0").status_code == 422
    assert client.get("/collections/nope/items").status_code == 404


@needs_database
def test_the_web_page(client):
    answer = client.get("/")
    assert answer.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in answer.headers["content-security-policy"]


@needs_database
def test_an_item_with_no_id_is_known_by_its_hash(client):
    ids = fill(client, {"text": "same"}, {"text": "same"})
    assert ids[0] == ids[1] and settled(client)["items"] == 1


@needs_database
def test_unchanged_text_is_not_embedded_again(client, platform):
    fill(client, ITEMS[0])
    settled(client)

    client.post("/collections/c/items", json={"items": [{**ITEMS[0], "data": {"new": 1}}]})
    settled(client)
    assert platform.submissions == 1
    assert client.get("/collections/c/items/a").json()["data"] == {"new": 1}

    client.post("/collections/c/items", json={"items": [{"id": "a", "text": "A dog"}]})
    settled(client)
    assert platform.submissions == 2
    assert found(client, text="hound") == ["a"]


@needs_database
def test_one_bad_item_keeps_all_out(client):
    client.post("/collections", json={
        "name": "c", "max_characters": 10, "required": {"company": "string", "year": "number"},
    })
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
    assert client.get("/collections/c").json()["items"] == 0


@needs_database
@pytest.mark.parametrize("body", [
    '{"items": [{"text": "a\\u0000b"}]}',
    '{"items": [{"text": "a", "data": {"k": "\\u0000"}}]}',
    '{"items": [{"text": "a\\ud800"}]}',
    '{"items": [{"text": "a", "data": {"k": NaN}}]}',
    '{"items": []}',
])
def test_what_the_database_cannot_store_is_refused(client, body):
    client.post("/collections", json={"name": "c"})
    answer = client.post(
        "/collections/c/items", content=body, headers={"content-type": "application/json"}
    )
    assert answer.status_code == 422


@needs_database
def test_an_unknown_language(client):
    answer = client.post("/collections", json={"name": "c", "language": "klingon"})
    assert answer.status_code == 422 and "klingon" in answer.text


# ---------------------------------------------------------------------------
# Embedding in the background
# ---------------------------------------------------------------------------

@needs_database
def test_a_text_the_model_cannot_take_is_marked_failed(client):
    fill(client, ITEMS[0], {"id": "x", "text": "poison"})
    assert settled(client)["failed"] == 1
    item = client.get("/collections/c/items/x").json()
    assert (item["status"], item["error"]) == ("failed", "cannot embed this")


@needs_database
def test_a_model_that_is_down_holds_up_its_own_items_alone(client, platform):
    platform.refusing = "acme/broken"
    client.post("/collections", json={"name": "broken", "model": "acme/broken"})
    client.post("/collections/broken/items", json={"items": [{"text": "one"}] })
    fill(client, *ITEMS)

    assert settled(client)["ready"] == 4
    stats = client.get("/collections/broken").json()
    assert stats["waiting"] == 1 and "did not fit on GPU" in stats["problem"]
    assert client.post("/collections/broken/query", json={"text": "x"}).status_code == 503

    platform.refusing = None
    stats = settled(client, "broken")
    assert (stats["ready"], stats["problem"]) == (1, None)


@needs_database
def test_it_carries_on_after_a_restart(start, platform):
    model = "sentence-transformers/all-minilm-l6-v2"

    with start() as client:
        platform.refusing = model
        fill(client, *ITEMS)
        assert client.get("/collections/c").json()["waiting"] == 4

    platform.refusing = None

    with start() as client:
        stats = settled(client)
        assert (stats["items"], stats["ready"]) == (4, 4)


@needs_database
def test_storing_items_does_not_wait_for_the_model(client, platform):
    platform.refusing = "sentence-transformers/all-minilm-l6-v2"
    client.post("/collections", json={"name": "c"})

    for batch in range(10):
        items = [{"id": f"{batch}/{i}", "text": f"contract {batch} {i}"} for i in range(1000)]
        assert client.post("/collections/c/items", json={"items": items}).status_code == 202

    assert client.get("/collections/c").json()["waiting"] == 10_000
    assert found(client, keywords='"contract 7 77"') == ["7/77"]


@needs_database
def test_another_model_embeds_the_texts_again(client, platform):
    fill(client, *ITEMS)
    settled(client)

    platform.refusing = CLIP
    answer = client.patch("/collections/c", json={"model": CLIP})
    assert (answer.status_code, answer.json()["model"]) == (200, CLIP)
    assert client.get("/collections/c").json()["waiting"] == 4
    assert found(client, keywords="contracts") == ["a"]

    platform.refusing = None
    stats = settled(client)
    assert (stats["ready"], stats["dimensions"]) == (4, 7)
    assert found(client, text="dog", top_k=1) == ["c"]


@needs_database
def test_an_answer_from_the_former_model_is_not_stored(client, load):
    store = load("semantic-search", "store")
    fill(client, ITEMS[0])
    settled(client)
    item = client.get("/collections/c/items/a").json()

    async def late():
        async with await store.connect() as connection:
            await store.run(
                connection, "embedding_create_text", collection="c", id="a",
                hash=item["content_hash"], model="acme/former", embedding="[1,2]", error="",
            )

    asyncio.run(late())
    assert client.get("/collections/c").json()["dimensions"] == 5


@needs_database
def test_other_changes_to_a_collection(client, platform):
    fill(client, ITEMS[0])
    settled(client)
    before = platform.submissions

    client.patch("/collections/c", json={"max_characters": 5, "required": {"company": "string"}})
    settled(client)
    assert platform.submissions == before
    assert client.post("/collections/c/items", json={"items": [{"text": "short"}]}).status_code == 422
    assert client.patch("/collections/nope", json={}).status_code == 404

    # An image model can come later, and cannot change under the images.
    assert client.patch("/collections/c", json={"image_model": CLIP}).status_code == 200
    dog = {"image": picture("a dog"), "data": {"company": "acme"}}
    assert client.post("/collections/c/items", json={"items": [dog]}).status_code == 202
    assert client.patch("/collections/c", json={"image_model": "acme/other"}).status_code == 409


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------

PICTURES = [
    {"id": "dog", "image": picture("a hound"), "data": {"year": 2020}},
    {"id": "bill", "image": picture("a bill"), "text": "An invoice from Acme", "data": {"year": 2023}},
    {"id": "note", "text": "The dog is at the vet"},
]


def stored_images(client) -> int:
    with psycopg.connect(DATABASE) as connection:
        return connection.execute("SELECT count(image) FROM items").fetchone()[0]


@needs_database
def test_images_from_start_to_finish(client):
    fill(client, *PICTURES, image_model=CLIP)
    stats = settled(client)
    assert (stats["items"], stats["ready"], stats["texts"], stats["images"]) == (3, 3, 2, 2)
    assert (stats["dimensions"], stats["image_dimensions"]) == (5, 7)
    assert stored_images(client) == 0

    assert found(client, image=picture("a dog"), top_k=1) == ["dog"]
    assert set(found(client, text="dog", top_k=2)) == {"dog", "note"}
    assert found(client, image=picture("a dog"), data={"year": {"gt": 2021}}) == ["bill"]
    assert found(client, keywords="invoice", image=picture("a bill"))[0] == "bill"

    item = client.get("/collections/c/items/dog").json()
    assert len(item["image_hash"]) == 64 and item["text"] == ""


@needs_database
def test_an_image_with_no_id_is_known_by_its_hash(client):
    ids = fill(client, {"image": picture("x"), "text": "one"}, image_model=CLIP)
    same = {"image": "data:image/png;base64," + picture("x"), "text": "two"}
    assert client.post("/collections/c/items", json={"items": [same]}).json()["ids"] == ids


@needs_database
def test_updating_an_item_with_an_image(client, platform):
    fill(client, PICTURES[1], image_model=CLIP)
    settled(client)
    before = client.get("/collections/c/items/bill").json()["image_hash"]
    assert platform.submissions == 2

    # No image: the one that was there stays.
    client.post("/collections/c/items", json={"items": [{"id": "bill", "text": "Paid"}]})
    settled(client)
    assert platform.submissions == 3
    assert client.get("/collections/c/items/bill").json()["image_hash"] == before
    assert found(client, image=picture("a bill")) == ["bill"]

    # The same image: not embedded again, and not kept.
    client.post("/collections/c/items", json={"items": [{**PICTURES[1], "text": "Paid"}]})
    settled(client)
    assert (platform.submissions, stored_images(client)) == (4, 0)     # the 4th was the query's

    # Another image.
    client.post("/collections/c/items", json={"items": [{"id": "bill", "image": picture("a dog")}]})
    settled(client)
    assert client.get("/collections/c/items/bill").json()["image_hash"] != before
    assert found(client, image=picture("a dog")) == ["bill"]


@needs_database
def test_an_image_waits_through_a_restart(start, platform):
    with start() as client:
        platform.refusing = CLIP
        fill(client, *PICTURES, image_model=CLIP)
        time.sleep(0.2)
        stats = client.get("/collections/c").json()
        assert (stats["ready"], stats["waiting"]) == (1, 2)
        assert "did not fit" in stats["problem"] and stored_images(client) == 2

    platform.refusing = None

    with start() as client:
        assert settled(client)["ready"] == 3
        assert stored_images(client) == 0


@needs_database
@pytest.mark.parametrize("item", [
    {"id": "x", "image": base64.b64encode(b"poison").decode()},
    {"id": "x", "image": picture("a dog"), "text": "poison"},
])
def test_an_image_is_dropped_when_its_item_fails(client, item):
    fill(client, item, image_model=CLIP)
    assert settled(client)["failed"] == 1
    assert stored_images(client) == 0


@needs_database
def test_a_collection_without_an_image_model_takes_no_images(client):
    client.post("/collections", json={"name": "c"})
    answer = client.post("/collections/c/items", json={"items": [PICTURES[0]]})
    assert answer.status_code == 422 and "image_model" in answer.text
    assert client.post("/collections/c/query", json={"image": picture("x")}).status_code == 422


@needs_database
@pytest.mark.parametrize("item", [{}, {"image": "not base64!"}, {"image": ""}, {"id": "x", "data": {}}])
def test_an_item_needs_something_to_embed(client, item):
    client.post("/collections", json={"name": "c", "image_model": CLIP})
    assert client.post("/collections/c/items", json={"items": [item]}).status_code == 422


@needs_database
def test_a_database_from_the_first_version_is_brought_up_to_date(start):
    with psycopg.connect(DATABASE) as connection:
        connection.execute("""
            CREATE TABLE collections (
                name text PRIMARY KEY, model text NOT NULL, language regconfig NOT NULL,
                max_characters int NOT NULL, required jsonb NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now());
            CREATE TABLE items (
                collection text NOT NULL REFERENCES collections ON DELETE CASCADE,
                id text NOT NULL, text text NOT NULL, data jsonb NOT NULL,
                content_hash text NOT NULL, words tsvector NOT NULL, embedding vector,
                error text, updated_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (collection, id));
            CREATE INDEX items_waiting ON items (updated_at) WHERE embedding IS NULL AND error IS NULL;
            INSERT INTO collections VALUES ('c', 'acme/small', 'english', 1000, '{}');
            INSERT INTO items VALUES
                ('c', 'old', 'A dog', '{}', 'h1', 'dog', '[0.01,0,0,1,0]'),
                ('c', 'waiting', 'A bill', '{}', 'h2', 'bill', NULL);
        """)

    for _ in range(2):
        with start() as client:
            stats = settled(client)
            assert (stats["ready"], stats["images"]) == (2, 0)
            assert found(client, text="hound", top_k=1) == ["old"]


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------

@needs_database
def test_by_meaning(client):
    fill(client, *ITEMS)
    settled(client)
    assert found(client, text="dog", top_k=1) == ["c"]

    items = client.post("/collections/c/query", json={"text": "agreement"}).json()["items"]
    assert items[0]["id"] == "a"
    assert [i["distance"] for i in items] == sorted(i["distance"] for i in items)


@needs_database
def test_by_words(client):
    fill(client, *ITEMS)
    assert found(client, keywords="contracts") == ["a"]
    assert found(client, keywords="42-7") == ["d/1"]
    assert found(client, keywords="contract hound") == []
    assert found(client, keywords="contract or hound") == ["a", "c"]
    assert found(client, keywords="agreement -termination") == []


@needs_database
@pytest.mark.parametrize("data, ids", [
    ({"company": "acme"}, ["a", "b"]),
    ({"year": {"gt": 2021}}, ["b", "c"]),
    ({"year": {"lt": 2021}}, ["a"]),
    ({"company": "acme", "year": {"gte": 2021}}, ["b"]),
    ({"company": {"in": ["globex", "nobody"]}}, ["c", "d/1"]),
    ({"company": {"ne": "acme"}}, ["c", "d/1"]),
    ({"tags": "loud"}, ["c"]),
    ({"signed": {"gt": "2021-01-01"}}, ["d/1"]),
    ({"year": {"gt": "2021"}}, []),
    ({"nothing": 1}, []),
])
def test_by_data(client, data, ids):
    fill(client, *ITEMS)
    assert found(client, data=data) == ids


@needs_database
def test_conditions_hold_for_every_kind_of_search(client):
    fill(client, *ITEMS)
    settled(client)
    old = {"year": {"lt": 2021}}
    assert found(client, text="agreement", data=old) == ["a"]
    assert found(client, keywords="contract or agreement", data=old) == ["a"]
    assert found(client, text="agreement", keywords="contract or agreement", data=old) == ["a"]


@needs_database
def test_an_item_high_in_both_lists_comes_first(client):
    fill(client, *ITEMS)
    settled(client)
    assert found(client, text="agreement", keywords="termination")[0] == "b"
    assert len(found(client, text="agreement", keywords="termination", top_k=2)) == 2


@needs_database
def test_a_bad_condition_says_what_there_is(client):
    client.post("/collections", json={"name": "c"})
    answer = client.post("/collections/c/query", json={"data": {"year": {"after": 1}}})
    assert answer.status_code == 422 and "gte" in answer.json()["detail"]


@needs_database
def test_fields(client):
    fill(client, *ITEMS, {"id": "e", "text": "odd", "data": {"year": "2023"}})
    rows = {(f["name"], f["type"]): f for f in client.get("/collections/c/fields").json()}

    year = rows["year", "number"]
    assert (year["items"], year["distinct_values"], year["lowest"], year["highest"]) == (3, 2, 2020, 2023)
    assert year["commonest"][0] == {"value": 2023, "items": 2}
    assert rows["year", "string"]["items"] == 1
    assert (rows["tags", "string"]["items"], rows["tags", "string"]["distinct_values"]) == (1, 2)
