"""semantic-search: a database of texts, searched by meaning, by words and
by conditions on their data.

Its records are items, and items are kept in collections. An operation is
named for what it does to them: create, read, update, delete or query.

    main.py         the HTTP API
    store.py        runs the statements in sql/
    conditions.py   a query's data, as a Postgres jsonpath
    embed.py        embeddings from the platform, and the queue of items
                    that wait for one
"""

import asyncio
import hashlib
import json

from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

import embed
import store

from conditions import jsonpath

DEFAULT_MODEL = "sentence-transformers/all-minilm-l6-v2"

# Seconds a query waits for its embedding. The platform gives an
# application 30 seconds to answer.
QUERY_WAIT = 25

# How far down a list a place still counts when two lists are merged: the
# usual constant of reciprocal rank fusion.
RANK_CONSTANT = 60

# Items taken from each list before they are merged, for each one asked for.
MERGE_DEPTH = 5

# Whether an operation leaves the database as it was. The tags are in the
# OpenAPI document, for whoever decides what a caller may do.
READ = ["read"]
WRITE = ["write"]

FieldType = Literal["string", "number", "boolean"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    await store.create_schema()

    async with embed.client() as platform:
        app.state.indexer = embed.Indexer(platform)
        task = asyncio.create_task(app.state.indexer.run())
        yield
        task.cancel()


app = FastAPI(title="semantic-search", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def refuse(request: Request, error: RequestValidationError) -> JSONResponse:
    """What is wrong and where, without the input: it may be a thousand
    items, or hold the very character that cannot be written."""
    detail = [{"loc": e["loc"], "msg": e["msg"]} for e in error.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


# ---------------------------------------------------------------------------
# What is sent and returned
# ---------------------------------------------------------------------------

def storable(value):
    """Refuse the little that JSON allows and Postgres cannot store."""
    try:
        written = json.dumps(value, allow_nan=False)
        json.dumps(value, ensure_ascii=False).encode()
    except ValueError:
        raise ValueError("holds a character or number that the database cannot store") from None

    if "\\u0000" in written:
        raise ValueError("holds a null character, which the database cannot store")

    return value


class Collection(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=100)
    model: str = Field(DEFAULT_MODEL, description="The text-embedding model, for good.")
    language: str = Field("english", description="For keywords: a Postgres text search language, or simple.")
    max_characters: int = Field(
        1000, ge=1, description="Longer texts are refused, since the model would ignore their end."
    )
    required: dict[str, FieldType] = Field(
        default={}, description="Fields that every item's data must have, with their types."
    )


class CollectionStats(Collection):
    items: int
    ready: int
    waiting: int
    failed: int
    dimensions: int | None
    content_bytes: int
    vector_bytes: int
    index_bytes: int = Field(description="The indexes, which all collections share.")
    updated_at: datetime | None
    problem: str | None = Field(None, description="Why waiting items are not being embedded.")


class FieldSummary(BaseModel):
    name: str
    type: str
    items: int = Field(description="How many items have it, with this type.")
    distinct_values: int
    lowest: object
    highest: object
    commonest: list[dict]


class Item(BaseModel):
    id: str | None = Field(None, min_length=1, max_length=500, description="The text's hash when left out.")
    text: str = Field(min_length=1)
    data: dict = Field(default={}, description="Anything about the text; queries put conditions on it.")

    _storable = field_validator("id", "text", "data")(storable)


class Items(BaseModel):
    items: list[Item] = Field(min_length=1, max_length=1000)


class Created(BaseModel):
    ids: list[str]


class Query(BaseModel):
    text: str | None = Field(None, min_length=1, description="Finds items with a similar meaning.")
    keywords: str | None = Field(
        None, min_length=1,
        description='Finds items that contain all of these words. "a phrase" in quotes, or, and -word work.',
    )
    data: dict = Field(
        default={},
        description=(
            'Conditions that every result meets, such as {"company": "acme", "year": {"gt": 2021}}. '
            "Comparisons: gt, gte, lt, lte, ne, in. read_fields lists what there is."
        ),
    )
    top_k: int = Field(10, ge=1, le=1000, description="The most items to return.")

    _storable = field_validator("text", "keywords", "data")(storable)


class Match(BaseModel):
    id: str
    text: str
    data: dict
    distance: float | None = Field(None, description="From the query's text: 0 is alike, 1 unrelated.")


class Matches(BaseModel):
    items: list[Match]


# ---------------------------------------------------------------------------
# Collections
# ---------------------------------------------------------------------------

async def find(connection, collection: str) -> dict:
    rows = await store.run(connection, "collection_read", name=collection)

    if not rows:
        raise HTTPException(404, f"no collection '{collection}'")

    return rows[0]


@app.post("/collections", status_code=201, tags=WRITE)
async def create_collection(collection: Collection) -> Collection:
    """Create a collection."""
    collection.model = collection.model.lower()

    async with await store.connect() as connection:
        try:
            made = await store.run(
                connection, "collection_create",
                **collection.model_dump(exclude={"required"}),
                required=json.dumps(collection.required),
            )
        except store.UnknownLanguage:
            raise HTTPException(422, f"no text search language '{collection.language}'") from None

    if not made:
        raise HTTPException(409, f"there is a collection '{collection.name}'")

    return collection


@app.get("/collections", tags=READ)
async def read_collections() -> list[Collection]:
    """Read the list of collections that can be queried."""
    async with await store.connect() as connection:
        return await store.run(connection, "collections_read")


@app.get("/collections/{collection}", tags=READ)
async def read_collection(collection: str) -> CollectionStats:
    """Read one collection's statistics: how many items it holds, how many
    are ready to be found by meaning, and the space they take."""
    async with await store.connect() as connection:
        found = await find(connection, collection)
        (numbers,) = await store.run(connection, "collection_read_stats", collection=collection)

    problem = app.state.indexer.problem(found["model"]) if numbers["waiting"] else None
    return CollectionStats(**found, **numbers, problem=problem)


@app.get("/collections/{collection}/fields", tags=READ)
async def read_fields(collection: str, commonest: int = 10) -> list[FieldSummary]:
    """Read the fields in a collection's data, which a query can put
    conditions on: their types, how many items have them, their range and their
    commonest values. Use this before giving a query conditions."""
    async with await store.connect() as connection:
        await find(connection, collection)
        rows = await store.run(connection, "fields_read", collection=collection, commonest=max(commonest, 0))

    return [FieldSummary(**{**row, "commonest": row["commonest"] or []}) for row in rows]


@app.delete("/collections/{collection}", status_code=204, tags=WRITE)
async def delete_collection(collection: str) -> None:
    """Delete a collection and all its items."""
    async with await store.connect() as connection:
        if not await store.run(connection, "collection_delete", name=collection):
            raise HTTPException(404, f"no collection '{collection}'")


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------

def json_type(value) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    return "string" if isinstance(value, str) else type(value).__name__


def problems(item: Item, collection: dict) -> list[str]:
    """What keeps an item out of a collection."""
    found = []

    if len(item.text) > collection["max_characters"]:
        found.append(
            f"text has {len(item.text)} characters and the collection takes "
            f"{collection['max_characters']}; split it into several items"
        )

    for field, wanted in sorted(collection["required"].items()):
        if field not in item.data:
            found.append(f"data has no '{field}'")
        elif json_type(item.data[field]) != wanted:
            found.append(f"data's '{field}' is a {json_type(item.data[field])}, not a {wanted}")

    return found


@app.post("/collections/{collection}/items", status_code=202, tags=WRITE)
async def create_items(collection: str, body: Items) -> Created:
    """Create items, and update those whose ids are there already. All are
    stored or none. They are found by words and data at once, and by
    meaning when their embeddings are ready."""
    ids = []

    async with await store.connect() as connection:
        found = await find(connection, collection)
        refused = [
            {"item": position, "id": item.id, "problems": wrong}
            for position, item in enumerate(body.items)
            if (wrong := problems(item, found))
        ]

        if refused:
            raise HTTPException(422, refused)

        for item in body.items:
            content_hash = hashlib.sha256(item.text.encode()).hexdigest()
            ids.append(item.id or content_hash)
            await store.run(
                connection, "item_create", collection=collection, id=ids[-1], text=item.text,
                data=json.dumps(item.data), content_hash=content_hash, language=found["language"],
            )

    app.state.indexer.wake()
    return Created(ids=ids)


@app.get("/collections/{collection}/items/{id:path}", tags=READ)
async def read_item(collection: str, id: str) -> dict:
    """Read one item, with its content hash and whether it is ready."""
    async with await store.connect() as connection:
        rows = await store.run(connection, "item_read", collection=collection, id=id)

    if not rows:
        raise HTTPException(404, f"no item '{id}' in '{collection}'")

    return rows[0]


@app.delete("/collections/{collection}/items/{id:path}", status_code=204, tags=WRITE)
async def delete_item(collection: str, id: str) -> None:
    """Delete one item."""
    async with await store.connect() as connection:
        if not await store.run(connection, "item_delete", collection=collection, id=id):
            raise HTTPException(404, f"no item '{id}' in '{collection}'")


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------

def merge(lists: list[list[dict]], top_k: int) -> list[dict]:
    """One list from several, by reciprocal rank fusion: an item scores
    for its place in each list, so one that is high in both comes first."""
    scores, rows = {}, {}

    for ranked in lists:
        for place, row in enumerate(ranked, start=1):
            scores[row["id"]] = scores.get(row["id"], 0) + 1 / (RANK_CONSTANT + place)
            rows[row["id"]] = {**row, **rows.get(row["id"], {})}

    return [rows[id] for id in sorted(rows, key=lambda id: (-scores[id], id))[:top_k]]


async def query_embedding(model: str, text: str) -> str:
    try:
        return await asyncio.wait_for(
            embed.embed(app.state.indexer.platform, model, text), QUERY_WAIT
        )
    except asyncio.TimeoutError:
        raise HTTPException(503, "the model is still loading or busy; try again shortly") from None
    except embed.Unavailable as e:
        raise HTTPException(503, str(e)) from None
    except embed.Refused as e:
        raise HTTPException(422, str(e)) from None


@app.post("/collections/{collection}/query", tags=READ)
async def query(collection: str, body: Query) -> Matches:
    """Query a collection, best matches first. text finds items with a
    similar meaning, and keywords those that contain the words; give both
    to have the two merged. data limits the results to items that meet its
    conditions, and on its own reads them."""
    try:
        conditions = jsonpath(body.data)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None

    async with await store.connect() as connection:
        found = await find(connection, collection)

    embedding = await query_embedding(found["model"], body.text) if body.text else None

    both = body.text and body.keywords
    limits = {
        "collection": collection,
        "conditions": conditions,
        "limit": body.top_k * MERGE_DEPTH if both else body.top_k,
    }
    lists = []

    async with await store.connect() as connection:
        if embedding:
            lists.append(await store.run(connection, "query_meaning", embedding=embedding, **limits))
        if body.keywords:
            lists.append(await store.run(
                connection, "query_words", keywords=body.keywords, language=found["language"], **limits
            ))
        if not lists:
            lists.append(await store.run(connection, "query_data", **limits))

    return Matches(items=merge(lists, body.top_k) if both else lists[0])
