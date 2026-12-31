"""semantic-search with its database: the statements in sql/, against
Postgres with pgvector, and the embeddings made in the background, whose
queue is in the tables. A stand-in takes the place of the models.

TEST_DATABASE_URL names the database. Its tables are dropped.
"""

import asyncio
import base64
import os
import time

import httpx
import psycopg
import pytest

from fastapi.testclient import TestClient

from standin import CLIP, Platform, picture

DATABASE = os.environ["TEST_DATABASE_URL"]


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

    monkeypatch.setenv("MARIGOLD_APPLICATION_DATABASE_URL", DATABASE)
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
# Collections and items
# ---------------------------------------------------------------------------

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


def test_an_empty_collection(client):
    client.post("/collections", json={"name": "c"})
    assert client.get("/collections/c").json()["items"] == 0
    assert client.get("/collections/c/fields").json() == []
    assert found(client, text="anything") == []


def test_items_one_by_one(client):
    fill(client, *ITEMS)
    settled(client)
    item = client.get("/collections/c/items/d/1").json()
    assert (item["status"], len(item["content_hash"])) == ("ready", 64)
    assert client.delete("/collections/c/items/d/1").status_code == 204
    assert client.get("/collections/c/items/d/1").status_code == 404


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


def test_an_item_with_no_id_is_known_by_its_hash(client):
    ids = fill(client, {"text": "same"}, {"text": "same"})
    assert ids[0] == ids[1] and settled(client)["items"] == 1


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


def test_an_unknown_language(client):
    answer = client.post("/collections", json={"name": "c", "language": "klingon"})
    assert answer.status_code == 422 and "klingon" in answer.text


# ---------------------------------------------------------------------------
# Embedding in the background
# ---------------------------------------------------------------------------

def test_a_text_the_model_cannot_take_is_marked_failed(client):
    fill(client, ITEMS[0], {"id": "x", "text": "poison"})
    assert settled(client)["failed"] == 1
    item = client.get("/collections/c/items/x").json()
    assert (item["status"], item["error"]) == ("failed", "cannot embed this")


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


def test_storing_items_does_not_wait_for_the_model(client, platform):
    platform.refusing = "sentence-transformers/all-minilm-l6-v2"
    client.post("/collections", json={"name": "c"})

    for batch in range(10):
        items = [{"id": f"{batch}/{i}", "text": f"contract {batch} {i}"} for i in range(1000)]
        assert client.post("/collections/c/items", json={"items": items}).status_code == 202

    assert client.get("/collections/c").json()["waiting"] == 10_000
    assert found(client, keywords='"contract 7 77"') == ["7/77"]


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


def test_an_image_with_no_id_is_known_by_its_hash(client):
    ids = fill(client, {"image": picture("x"), "text": "one"}, image_model=CLIP)
    same = {"image": "data:image/png;base64," + picture("x"), "text": "two"}
    assert client.post("/collections/c/items", json={"items": [same]}).json()["ids"] == ids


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


@pytest.mark.parametrize("item", [
    {"id": "x", "image": base64.b64encode(b"poison").decode()},
    {"id": "x", "image": picture("a dog"), "text": "poison"},
])
def test_an_image_is_dropped_when_its_item_fails(client, item):
    fill(client, item, image_model=CLIP)
    assert settled(client)["failed"] == 1
    assert stored_images(client) == 0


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

def test_by_meaning(client):
    fill(client, *ITEMS)
    settled(client)
    assert found(client, text="dog", top_k=1) == ["c"]

    items = client.post("/collections/c/query", json={"text": "agreement"}).json()["items"]
    assert items[0]["id"] == "a"
    assert [i["distance"] for i in items] == sorted(i["distance"] for i in items)


def test_by_words(client):
    fill(client, *ITEMS)
    assert found(client, keywords="contracts") == ["a"]
    assert found(client, keywords="42-7") == ["d/1"]
    assert found(client, keywords="contract hound") == []
    assert found(client, keywords="contract or hound") == ["a", "c"]
    assert found(client, keywords="agreement -termination") == []


def test_bm25_ranks_what_the_words_find(client):
    texts = {
        "long": "termination " + "of the agreement between both parties " * 5,
        "short": "termination of the agreement",
        "rare": "indemnity between both parties of the agreement",
        "often": "agreement agreement agreement",
        "other": "a dog",
    }
    fill(client, *({"id": id, "text": text} for id, text in texts.items()))
    words = "agreement or termination or indemnity"
    ranked = found(client, keywords=words, keywords_ranking="bm25")

    # Three items have "agreement" alone or nearly so: a word that one item
    # has outweighs it, however often it comes.
    assert ranked[:2] == ["rare", "short"] and ranked[-1] == "often"
    assert sorted(ranked) == sorted(found(client, keywords=words))


@pytest.mark.parametrize("keywords", [
    "contracts", "42-7", "contract hound", "contract or hound", "agreement -termination", "-hound",
    '"contract with"', "the", "'", '"', "O'Brien", "a\\b", "c:\\dir",
])
def test_both_rankings_find_the_same(client, keywords):
    fill(client, *ITEMS, {"id": "q", "text": "Mr O'Brien keeps a\\b in c:\\dir"})
    ranked = found(client, keywords=keywords, keywords_ranking="bm25")
    assert sorted(ranked) == sorted(found(client, keywords=keywords))


def test_bm25_with_conditions_and_with_another_part(client):
    fill(client, *ITEMS)
    settled(client)
    old = {"year": {"lt": 2021}}
    assert found(client, keywords="contract or agreement", keywords_ranking="bm25", data=old) == ["a"]
    assert found(client, text="agreement", keywords="termination", keywords_ranking="bm25")[0] == "b"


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


def test_conditions_hold_for_every_kind_of_search(client):
    fill(client, *ITEMS)
    settled(client)
    old = {"year": {"lt": 2021}}
    assert found(client, text="agreement", data=old) == ["a"]
    assert found(client, keywords="contract or agreement", data=old) == ["a"]
    assert found(client, text="agreement", keywords="contract or agreement", data=old) == ["a"]


def test_fields(client):
    fill(client, *ITEMS, {"id": "e", "text": "odd", "data": {"year": "2023"}})
    rows = {(f["name"], f["type"]): f for f in client.get("/collections/c/fields").json()}

    year = rows["year", "number"]
    assert (year["items"], year["distinct_values"], year["lowest"], year["highest"]) == (3, 2, 2020, 2023)
    assert year["commonest"][0] == {"value": 2023, "items": 2}
    assert rows["year", "string"]["items"] == 1
    assert (rows["tags", "string"]["items"], rows["tags", "string"]["distinct_values"]) == (1, 2)
