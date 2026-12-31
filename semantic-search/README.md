# semantic-search

A database of texts and images that is queried by meaning.

Its records are **items**: a text, an image, or both, and a JSON object
of data about them. Items are kept in **collections**. A query finds
items by meaning, by the words in their texts, by a similar image, and
by conditions on their data.

## Operations

| | Collection | Item | Access |
|---|---|---|---|
| Create | `POST /collections` | `POST /collections/{name}/items` | write |
| Read | `GET /collections/{name}` | `GET /collections/{name}/items/{id}` | read |
| Update | `PATCH /collections/{name}` | `POST /collections/{name}/items`, with an `id` that exists | write |
| Delete | `DELETE /collections/{name}` | `DELETE /collections/{name}/items/{id}` | write |
| Read all | `GET /collections` | `GET /collections/{name}/items`, a page at a time | read |
| Read the fields in the data | `GET /collections/{name}/fields` | | read |
| Query | | `POST /collections/{name}/query` | read |

Routes are under `/apps/semantic-search/api`, and are documented at
`/apps/semantic-search/api/docs`. Language models have three of them as
tools, all read: `read_collections`, `read_fields` and `query`.

## Web page

`http://localhost:8000/apps/semantic-search/` shows a collection's
statistics, its items a page at a time, and the fields in their data,
and runs queries. It uses the operations above, reads only, and loads
nothing from other sites. Select a value under **Fields in the data** to
add it to the conditions.

## Example

```sh
A=http://localhost:8000/apps/semantic-search/api
J='Content-Type: application/json'

# create a collection
curl -s $A/collections -H "$J" -d '{"name": "contracts"}'

# create an item
curl -s $A/collections/contracts/items -H "$J" -d '{"items": [
  {"id": "acme/p12",
   "text": "Either party may end this agreement with 30 days notice.",
   "data": {"company": "acme", "year": 2023, "page": 12}}]}'

# query
curl -s $A/collections/contracts/query -H "$J" -d '{
  "text": "how can we get out of this",
  "data": {"company": "acme", "year": {"gt": 2021}},
  "top_k": 10}'

# update the item: the same id
curl -s $A/collections/contracts/items -H "$J" -d '{"items": [
  {"id": "acme/p12",
   "text": "Either party may end this agreement with 60 days notice.",
   "data": {"company": "acme", "year": 2024, "page": 12}}]}'

# read, then delete, the item
curl -s $A/collections/contracts/items/acme/p12
curl -s -X DELETE $A/collections/contracts/items/acme/p12

# delete the collection
curl -s -X DELETE $A/collections/contracts
```

## Create a collection

| Setting | Default | Meaning |
|---|---|---|
| `name` | | lower case letters, digits and hyphens |
| `model` | `sentence-transformers/all-minilm-l6-v2` | the model that embeds its texts |
| `image_model` | none | the model that embeds its images. A collection without one takes no images |
| `max_characters` | 1000 | the longest text it takes |
| `required` | none | fields every item must have, such as `{"company": "string", "year": "number"}`. Types: `string`, `number`, `boolean` |
| `language` | `english` | how `keywords` treats word endings; `simple` leaves them alone |

All but `name` and `language` can be updated:

- **Another `model`** has every text embedded again, in the background.
  Meanwhile items are found by `keywords` and `data`, and by `text` as
  each is ready.
- **Another `image_model`** is possible while the collection has no
  images. Images are not kept, so they would have to be sent again.
- `max_characters` and `required` apply to items stored from then on.

| Model | For | Reads |
|---|---|---|
| `sentence-transformers/all-minilm-l6-v2` | English; small and fast | about 1000 characters |
| `baai/bge-base-en-v1.5` | English; between the other two in size | 512 tokens |
| `baai/bge-m3` | over 100 languages, and long texts; needs a GPU to be quick | about 30,000 characters |
| `qwen/qwen3-embedding-0.6b` | many languages, and long texts; needs a GPU to be quick | 32,000 tokens |

The authors of `bge-base-en-v1.5` and `qwen3-embedding-0.6b` recommend an
instruction before each query. Queries are embedded without one, which
lowers the results of these two models.

A model ignores the end of a text that is too long for it. Set
`max_characters` to suit the model. Any other `text-embedding` model on
the host can be named too.

For images, name `openai/clip-vit-base-patch32` as the `image_model`. It
places images and texts together, which is what lets a text find an
image.

## Create and update items

- Up to 1000 items in a request. All are stored, or none.
- Split long documents into several items, and put the document and page
  in `data`.
- An item with no `id` gets the hash of its image, or else of its text.
- Updating replaces the text and the data. An update that brings no image
  keeps the one that was there.

An item takes an `image` in base64, with or without a `text`:

```sh
curl -s $A/collections -H "$J" -d '{"name": "photos", "image_model": "openai/clip-vit-base-patch32"}'

echo "{\"items\": [{\"id\": \"beach.jpg\", \"image\": \"$(base64 -w0 beach.jpg)\",
  \"text\": \"Rhossili, looking south\", \"data\": {\"year\": 2024}}]}" |
  curl -s $A/collections/photos/items -H "$J" -d @-

curl -s $A/collections/photos/query -H "$J" -d '{"text": "a sandy beach"}'
```

The image is embedded and then dropped. Its hash is kept, as
`image_hash`; put the place of the original in `data`.

**Storing items does not wait for the model.** The request is answered
when the items are in the database, and they are embedded in the
background, so a large upload can be sent as fast as it goes, 1000 items
at a time. New items are found by `keywords` and `data` at once, and by
`text` when they are embedded. Work that waits carries on after a
restart, and once a model that could not load is back.
`GET /collections/{name}` counts the items that are `ready`, `waiting`
and `failed`.

## Read the items

`GET /collections/{name}/items` returns items in order of id, 50 at a
time, or up to 1000 with `limit`. Give `next` from the answer as `after`
to read the next page; it is null on the last.

```sh
curl -s "$A/collections/contracts/items?limit=100"
curl -s -G $A/collections/contracts/items -d limit=100 --data-urlencode "after=acme/p12"
```

## Query

Give any of these, together or alone:

| Field | Finds |
|---|---|
| `text` | items with a similar meaning, in their texts and their images |
| `image` | items with a similar image; in base64 |
| `keywords` | items containing every word, in any form: `contract` finds `contracts`. `"a phrase"`, `or` and `-word` work |
| `keywords_ranking` | how the `keywords` results are ordered: `postgres`, the default, or `bm25` |
| `data` | items that meet every condition |
| `top_k` | the most items to return: 10, or up to 1000 |

With more than one of `text`, `image` and `keywords`, the results are
merged, and items high in several come first.

Both rankings find the same items, and differ in their order:

| `keywords_ranking` | Puts first | 100,000 items, rare words | 100,000 items, words found in most |
|---|---|---|---|
| `postgres` | items with the words often and close together | about 1 ms | 0.1 to 0.4 s |
| `bm25` | items with the rarer words, and shorter texts | about 0.1 s | 1 to 3 s |

BM25 shows its difference when an item need not have every word:
`"keywords": "notice or termination or indemnity", "keywords_ranking": "bm25"`.

| Condition | Met by |
|---|---|
| `{"company": "acme"}` | that value; in a list, any of its values |
| `{"year": {"gte": 2020, "lt": 2023}}` | a range: `gt`, `gte`, `lt`, `lte` |
| `{"company": {"ne": "acme"}}` | another value |
| `{"company": {"in": ["acme", "globex"]}}` | any of these values |

An item that lacks the field, or holds it as another type, meets no
condition on it. `GET /collections/{name}/fields` shows which fields
there are, with their types and how many items have them. Dates compare
correctly when written `2021-06-30`.

## Evaluate the models

```sh
marigold application evaluate semantic-search
```

Runs every text model on every dataset. Files are downloaded on first
use, by the `fetch` application, which must be running.

| Dataset | Documents | Queries |
|---|---|---|
| `scifact` | 5,183 abstracts of scientific papers | 300 claims |
| `nfcorpus` | 3,600 texts on nutrition and health | 323 questions |
| `scidocs` | 25,000 scientific papers | 1,000 paper titles |
| `fiqa` | 57,000 answers on finance | 648 questions |

`scifact` is one archive. The others are separate files on Hugging Face,
at a fixed commit: `format = "beir-files"` in `evals/data.toml`.

To run one dataset or model:

```sh
marigold application evaluate semantic-search --dataset nfcorpus
marigold application evaluate semantic-search --alias model=baai/bge-base-en-v1.5
```

Each query is searched for in four ways:

| Column | Searches by |
|---|---|
| `meaning+bm25` | `text`, and any of its words as `keywords` ranked by BM25 |
| `meaning` | `text` |
| `bm25` | any of its words, ranked by BM25 |
| `postgres` | any of its words, ranked by Postgres |

The score is nDCG over the first 10 results: 1 when the right items come
first. The last two columns do not use the model, and are the same in
every row.

Your own documents say more about your use than these datasets do. Write
them in the BEIR layout and name the folder in a `data.toml`:

```toml
[mine]
format = "beir"
path = "my-documents"
score = ["ndcg@10"]
```

```sh
marigold application evaluate semantic-search --add-data data.toml --dataset mine
marigold application evaluate semantic-search --alias model=acme/another-model
```

The documents go in a collection called `evals-...`, which is deleted at
the end. [Evals](https://marigold.run/docs/evals.html) describes the
layout and the results.

## Storage

Items are in the application's own Postgres database. Each SQL statement
is a file in `sql/`, and runs in `psql`:

```sh
psql "$MARIGOLD_APPLICATION_DATABASE_URL" -v collection=contracts -v commonest=10 -f sql/fields_read.sql
```
