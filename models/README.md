# models

The models of a Marigold host, as four operations that suit every model
type.

| Operation | HTTP | Tool | Does |
|---|---|---|---|
| list | `GET /models?type=` | `models__list` | the models on the host, or those of one type |
| describe | `GET /models/{type}/{name}` | `models__describe` | what a model takes, as a JSON Schema |
| request | `POST /requests` | `models__request` | sends a model work, returns an `id` |
| result | `GET /results/{id}` | `models__result` | what came of it |

The HTTP paths are under `/apps/models/api`. The application brings no
models of its own: it offers those that other applications list in
their `models.yaml`.

## Use it from a terminal

```sh
A=http://localhost:8000/apps/models/api

curl -s "$A/models?type=instruct"
curl -s "$A/models/instruct/qwen/qwen3-0.6b"

curl -s $A/requests -H 'Content-Type: application/json' -d '{
  "type": "instruct", "name": "qwen/qwen3-0.6b",
  "input": {"messages": [{"role": "user", "content": "Hello"}]}}'

curl -s $A/results/<id>
```

## Results

`result` waits up to 20 seconds for work to end and otherwise answers
with a `status` of `queued` or `processing`; ask again with the same id.

| Model makes | `result` returns |
|---|---|
| text, scores, vectors | JSON |
| an image | the image |
| audio or video | JSON with `address`, a path on the platform's API |

Results belong to the user in the `X-User-Id` header, so the request for
a result carries the same header as the request for the work.

A program can use the [platform's API](https://marigold.run/docs/api.html)
directly. This application is for agents.
