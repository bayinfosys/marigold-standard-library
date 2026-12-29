"""semantic-search: a database of texts and images, searched by meaning, by
words and by conditions on their data.

Its records are items, and items are kept in collections. An operation is
named for what it does to them: create, read, update, delete or query.

    main.py         the HTTP API
    store.py        runs the statements in sql/
    conditions.py   a query's data, as a Postgres jsonpath
    page.html       the web page, which uses this API and nothing else
    embed.py        embeddings from the platform, and the queue of items
                    that wait for one
"""

import asyncio
import base64
import binascii
import hashlib
import json

from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query as QueryParameter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator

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


def image_bytes(image: str) -> bytes:
    """The image in a base64 string, which may be a data URL."""
    if image.startswith("data:"):
        image = image.partition(",")[2]

    try:
        found = base64.b64decode("".join(image.split()), validate=True)
    except (binascii.Error, ValueError):
        found = b""

    if not found:
        raise ValueError("the image is not base64")

    return found


def base64_image(value: str | None) -> str | None:
    """Plain base64, whatever form the image was sent in."""
    return None if value is None else base64.b64encode(image_bytes(value)).decode()


class Collection(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=100)
    model: str = Field(DEFAULT_MODEL, description="The text-embedding model.")
    image_model: str | None = Field(
        None,
        description="The image-embedding model. A collection without one takes no images.",
    )
    language: str = Field("english", description="For keywords: a Postgres text search language, or simple.")
    max_characters: int = Field(
        1000, ge=1, description="Longer texts are refused, since the model would ignore their end."
    )
    required: dict[str, FieldType] = Field(
        default={}, description="Fields that every item's data must have, with their types."
    )


class CollectionChanges(BaseModel):
    model: str | None = Field(None, description="Every text is embedded again, in the background.")
    image_model: str | None = Field(None, description="Possible while the collection has no images.")
    max_characters: int | None = Field(None, ge=1, description="For items stored from now on.")
    required: dict[str, FieldType] | None = Field(None, description="For items stored from now on.")


class CollectionStats(Collection):
    items: int
    ready: int
    waiting: int
    failed: int
    texts: int
    images: int
    dimensions: int | None
    image_dimensions: int | None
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
    id: str | None = Field(None, min_length=1, max_length=500, description="The hash of the image, or of the text, when left out.")
    text: str = ""
    image: str | None = Field(
        None, description="In base64. It is embedded and then dropped; its hash is kept."
    )
    data: dict = Field(default={}, description="Anything about the item; queries put conditions on it.")

    _storable = field_validator("id", "text", "data")(storable)
    _image = field_validator("image")(base64_image)

    @model_validator(mode="after")
    def _has_content(self):
        if not self.text and not self.image:
            raise ValueError("an item needs a text, an image, or both")
        return self


class Items(BaseModel):
    items: list[Item] = Field(min_length=1, max_length=1000)


class StoredItem(BaseModel):
    id: str
    text: str
    data: dict
    image_hash: str | None
    status: Literal["ready", "waiting", "failed"]
    error: str | None
    updated_at: datetime


class Page(BaseModel):
    items: list[StoredItem]
    next: str | None = Field(description="Give this as after for the next page; null on the last.")


class Created(BaseModel):
    ids: list[str]


class Query(BaseModel):
    text: str | None = Field(None, min_length=1, description="Finds items with a similar meaning, in their texts and their images.")
    image: str | None = Field(None, description="In base64. Finds items with a similar image.")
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

    keywords_ranking: Literal["postgres", "bm25"] = Field(
        "postgres",
        description=(
            "The order of what keywords finds, never what it finds. postgres is quick and puts "
            "items first that have the words often and close together. bm25 counts rare words for "
            "more and long texts for less, and is slower."
        ),
    )

    _storable = field_validator("text", "keywords", "data")(storable)
    _image = field_validator("image")(base64_image)


class Match(BaseModel):
    id: str
    text: str
    data: dict
    image_hash: str | None = None
    distance: float | None = Field(
        None, description="From the query to the item's text: 0 is alike, 1 unrelated."
    )
    image_distance: float | None = Field(None, description="From the query to the item's image.")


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
    collection.image_model = collection.image_model and collection.image_model.lower()

    async with await store.connect() as connection:
        try:
            made = await store.run(
                connection, "collection_create",
                **collection.model_dump(exclude={"required", "image_model"}),
                image_model=collection.image_model or "",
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

    problem = None

    if numbers["waiting"]:
        indexer = app.state.indexer
        problem = indexer.problem("text-embedding", found["model"]) or indexer.problem(
            "image-embedding", found["image_model"]
        )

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


@app.patch("/collections/{collection}", tags=WRITE)
async def update_collection(collection: str, body: CollectionChanges) -> Collection:
    """Update a collection's settings. With another model, its texts are
    embedded again in the background: they are found by words and data all
    the while, and by meaning as each is ready."""
    changes = body.model_dump(exclude_none=True)

    for field in ("model", "image_model"):
        if field in changes:
            changes[field] = changes[field].lower()

    async with await store.connect() as connection:
        found = await find(connection, collection)
        new = {**found, **changes}

        if new["image_model"] != found["image_model"]:
            (numbers,) = await store.run(connection, "collection_read_stats", collection=collection)

            if numbers["images"]:
                raise HTTPException(
                    409,
                    "the collection's images are not kept, so another model cannot embed them; "
                    "create a collection and send them to it",
                )

        await store.run(
            connection, "collection_update", name=collection, model=new["model"],
            image_model=new["image_model"] or "", max_characters=new["max_characters"],
            required=json.dumps(new["required"]),
        )

        if new["model"] != found["model"]:
            await store.run(connection, "embeddings_delete", collection=collection)

    app.state.indexer.wake()
    return Collection(**new)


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

    if item.image and not collection["image_model"]:
        found.append("the collection takes no images; create one with an image_model")

    for field, wanted in sorted(collection["required"].items()):
        if field not in item.data:
            found.append(f"data has no '{field}'")
        elif json_type(item.data[field]) != wanted:
            found.append(f"data's '{field}' is a {json_type(item.data[field])}, not a {wanted}")

    return found


@app.post("/collections/{collection}/items", status_code=202, tags=WRITE)
async def create_items(collection: str, body: Items) -> Created:
    """Create items, and update those whose ids are there already. All are
    stored or none. An update that brings no image keeps the one that was
    there. They are found by words and data at once, and by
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
            image_hash = hashlib.sha256(base64.b64decode(item.image)).hexdigest() if item.image else ""
            ids.append(item.id or image_hash or content_hash)
            await store.run(
                connection, "item_create", collection=collection, id=ids[-1], text=item.text,
                data=json.dumps(item.data), content_hash=content_hash, language=found["language"],
                image=item.image or "", image_hash=image_hash,
            )

    app.state.indexer.wake()
    return Created(ids=ids)


@app.get("/collections/{collection}/items", tags=READ)
async def read_items(
    collection: str, after: str = "", limit: Annotated[int, QueryParameter(ge=1, le=1000)] = 50
) -> Page:
    """Read a collection's items a page at a time, in order of id."""
    async with await store.connect() as connection:
        await find(connection, collection)
        # One more than the page, to know whether there is another.
        rows = await store.run(
            connection, "items_read", collection=collection, after=after, limit=limit + 1
        )

    more = len(rows) > limit
    return Page(items=rows[:limit], next=rows[limit - 1]["id"] if more else None)


@app.get("/collections/{collection}/items/{id:path}", tags=READ)
async def read_item(collection: str, id: str) -> dict:
    """Read one item, with the hashes of its text and image, and whether it is
    ready."""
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

def merge(parts: dict[str, list[list[dict]]], top_k: int) -> list[dict]:
    """One list from the results of each part of a query, by reciprocal rank
    fusion.

    An item scores for its place in each part, so one that is high for
    the text and for the keywords comes first. A text is looked for in
    texts and in images, and there an item scores for its better place: it
    may well have only one of the two.
    """
    scores, rows = {}, {}

    for lists in parts.values():
        best = {}

        for ranked in lists:
            for place, row in enumerate(ranked, start=1):
                best[row["id"]] = min(place, best.get(row["id"], place))
                rows[row["id"]] = {**row, **rows.get(row["id"], {})}

        for id, place in best.items():
            scores[id] = scores.get(id, 0) + 1 / (RANK_CONSTANT + place)

    return [rows[id] for id in sorted(rows, key=lambda id: (-scores[id], id))[:top_k]]


# keywords_ranking -> the statement for it.
WORD_SEARCHES = {"postgres": "query_words", "bm25": "query_words_bm25"}


async def query_embedding(type: str, model: str, input: str) -> str:
    try:
        return await asyncio.wait_for(
            embed.embed(app.state.indexer.platform, type, model, input), QUERY_WAIT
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
    similar meaning, in their texts and their images; image finds similar
    images; keywords finds the texts that contain the words. The results of
    each are merged. data limits them to items that meet its conditions,
    and on its own reads those items."""
    try:
        conditions = jsonpath(body.data)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None

    async with await store.connect() as connection:
        found = await find(connection, collection)

    if body.image and not found["image_model"]:
        raise HTTPException(422, "the collection has no images; it was created without an image_model")

    # What to embed: (part of the query, statement, model type, model, input).
    wanted = []

    if body.text:
        wanted.append(("text", "query_text", "text-embedding", found["model"], body.text))
    if body.text and found["image_model"]:
        # The text side of the model that embedded the images.
        wanted.append(("text", "query_image", "text-embedding", found["image_model"], body.text))
    if body.image:
        wanted.append(("image", "query_image", "image-embedding", found["image_model"], body.image))

    vectors = await asyncio.gather(*(query_embedding(*rest) for _, _, *rest in wanted))

    # What to run: (part of the query, statement, its values).
    searches = [
        (part, name, {"embedding": vector}) for (part, name, *_), vector in zip(wanted, vectors)
    ]

    if body.keywords:
        words = {"keywords": body.keywords, "language": found["language"]}
        searches.append(("keywords", WORD_SEARCHES[body.keywords_ranking], words))

    if not searches:
        searches.append(("data", "query_data", {}))

    limits = {
        "collection": collection,
        "conditions": conditions,
        "limit": body.top_k * MERGE_DEPTH if len(searches) > 1 else body.top_k,
    }
    parts = {}

    async with await store.connect() as connection:
        now = await find(connection, collection)

        if (now["model"], now["image_model"]) != (found["model"], found["image_model"]):
            raise HTTPException(503, "the collection's model has just changed; try again")

        for part, name, values in searches:
            parts.setdefault(part, []).append(await store.run(connection, name, **values, **limits))

    return Matches(items=merge(parts, body.top_k))


# ---------------------------------------------------------------------------
# The web page
# ---------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
async def page() -> FileResponse:
    return FileResponse(Path(__file__).parent / "page.html", headers={
        # The page runs its own script and calls this API. It loads nothing
        # from elsewhere.
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                                   "script-src 'unsafe-inline'; connect-src 'self'; img-src data:",
        "Cache-Control": "no-cache",
    })
