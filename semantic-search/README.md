# semantic-search

Keeps collections of texts and finds them by meaning, by words, and by
conditions on their data. Other applications send it what they have;
language models search it as a tool.

## Use it

```sh
A=http://localhost:8000/apps/semantic-search/api
J='Content-Type: application/json'

# a collection
curl -s $A/collections -H "$J" -d '{"name": "contracts"}'

# items
curl -s $A/collections/contracts/items -H "$J" -d '{"items": [
  {"id": "acme/p12", "text": "Either party may end this agreement...",
   "data": {"company": "acme", "year": 2023, "page": 12}}]}'

# a query
curl -s $A/collections/contracts/query -H "$J" -d '{
  "text": "how can we get out of this",
  "data": {"company": "acme", "year": {"gt": 2021}},
  "top_k": 10}'
```

| Route | Does |
|---|---|
| `POST /collections` | makes a collection |
| `GET /collections` | lists them; a tool |
| `GET /collections/{name}` | items ready, waiting and failed, and the space they take |
| `GET /collections/{name}/fields` | the fields in the items' data, with types, ranges and values; a tool |
| `DELETE /collections/{name}` | deletes the collection and its items |
| `POST /collections/{name}/items` | adds or replaces up to 1000 items |
| `GET`, `DELETE /collections/{name}/items/{id}` | one item |
| `POST /collections/{name}/query` | searches; a tool |

## Collections

| Setting | Default | Meaning |
|---|---|---|
| `model` | all-minilm-l6-v2 | the text-embedding model. It cannot be changed: make another collection |
| `language` | `english` | how `keywords` treats word endings; `simple` leaves them alone |
| `max_characters` | 1000 | longer texts are refused |
| `required` | none | fields every item must have, such as `{"company": "string", "year": "number"}` |

**Split long documents first**, and put the document and page in `data`.
An embedding model ignores the end of a text that is too long for it, so
that part would never be found.

**Name the fields you will search on in `required`.** A condition passes
over an item that lacks the field, or holds it as another type, and says
nothing about it. `fields` shows such gaps in a collection that exists.

## Queries

A query takes any of these together:

- `text` finds items with a similar meaning.
- `keywords` finds items that contain every word, in any form:
  `contract` finds `contracts`. `"a phrase"`, `or` and `-word` work.
- `data` sets conditions that every result meets.

With both `text` and `keywords`, the two lists are merged by rank. An
item that is high in both comes first.

| Condition | Meets it |
|---|---|
| `{"company": "acme"}` | equal; for a list, any of its values |
| `{"year": {"gte": 2020, "lt": 2023}}` | in a range: `gt`, `gte`, `lt`, `lte` |
| `{"company": {"ne": "acme"}}` | has the field, with another value |
| `{"company": {"in": ["acme", "globex"]}}` | any of these |

Dates compare correctly as text when written `2021-06-30`.

## How it works

Items go into the application's own Postgres database, and are embedded
in the background by a model on the platform. They are found by words
and data at once, and by meaning when they are ready. Work that was
waiting carries on after a restart. Each item keeps a hash of its text,
and a text that has not changed is not embedded again.

Every statement is a file in `sql/`, and runs in `psql` as it is:

```sh
psql "$DATABASE_URL" -v collection=contracts -v commonest=10 -f sql/fields.sql
```

Search by meaning compares the query with every item in the collection,
which took a fifth of a second for 100,000 items when it was measured.
