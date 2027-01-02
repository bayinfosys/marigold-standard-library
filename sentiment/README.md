# sentiment

Classifies a text as `negative`, `neutral` or `positive`. For other
labels, use a general classifier.

## Request

`POST /apps/sentiment/api/sentiment`

| Field | Required | Description |
|---|---|---|
| `text` | yes | text to classify, up to 20,000 characters |
| `model` | no | name of a `text-eval` or `instruct` model on the platform. Default: `cardiffnlp/twitter-roberta-base-sentiment-latest` |

```sh
marigold application install sentiment
marigold cache populate sentiment
marigold application start sentiment

curl -s http://localhost:8000/apps/sentiment/api/sentiment \
  -H 'Content-Type: application/json' \
  -d '{"text": "The battery lasts all day."}'
```

## Response

```json
{
  "label": "positive",
  "scores": {"negative": 0.01, "neutral": 0.07, "positive": 0.92},
  "model": "cardiffnlp/twitter-roberta-base-sentiment-latest"
}
```

| Field | Description |
|---|---|
| `label` | `negative`, `neutral` or `positive` |
| `scores` | probability of each label. 0 for a label that the model does not have. Null for language models |
| `model` | model used |

| Status | Meaning |
|---|---|
| 404 | no `text-eval` or `instruct` model of this name on the platform |
| 409 | the model failed to load |
| 422 | invalid request, or a model output that is not one of the labels |
| 503 | the model is loading or busy. Repeat the request |

The types are defined in `schema.py` and published at
`/apps/sentiment/api/openapi.json`. The operation is offered as the tool
`sentiment__sentiment`.

## In an application

```toml
[application]
requires = ["sentiment>=0.0.5"]
```

```python
response = httpx.post(
    f"{os.environ['MARIGOLD_API_BASE']}/apps/sentiment/api/sentiment",
    json={"text": text}, timeout=30,
)
response.raise_for_status()
label = response.json()["label"]
```

## Models

| Model | Type | Labels |
|---|---|---|
| `cardiffnlp/twitter-roberta-base-sentiment-latest` | `text-eval` | three |
| `distilbert/distilbert-base-uncased-finetuned-sst-2-english` | `text-eval` | negative, positive |
| `qwen/qwen3-0.6b`, `qwen/qwen3-1.7b` | `instruct` | three |
| `qwen/qwen3-8b` | `instruct` | three. Loaded in 4 bits; requires a GPU |

Other models can be used. The labels of a `text-eval` model must be
`negative`, `neutral` and `positive`, or two of them, in any case.

## Evaluate the models

```sh
marigold application evaluate sentiment     # sends the requests
marigold status queues                      # work that remains
marigold application evaluate sentiment     # scores what is complete
```

The models receive the same requests as from the application, and their
outputs are read in the same way. `sentiment` does not have to be
running. `fetch` downloads the data and must be running.

| Dataset | Texts | Labels |
|---|---|---|
| `sst-2` | 872 sentences from film reviews | negative, positive |

`exact` is the fraction of correct labels. An output that is not one of
the labels is incorrect, and so is `neutral`, which SST-2 does not have.
DistilBERT was trained on another part of SST-2; its authors report 0.913
on this one.

Other data, as CSV with a column of labels:

```toml
[mine]
format = "csv"
path = "reviews.csv"
expected = "label"
score = ["exact"]
```

```sh
marigold application evaluate sentiment --add-data data.toml --dataset mine
```

Other models, from a `models.yaml`:

```sh
marigold cache populate sentiment --add-models models.yaml
marigold application evaluate sentiment --add-models models.yaml
```

The CSV requires a `text` column. Labels must be `negative`, `neutral` or
`positive`.

## Files

| Path | Content |
|---|---|
| `main.py` | HTTP API |
| `schema.py` | request and response types |
| `inference.py` | requests and outputs of each model type. Shared with the evals |
| `evals/` | datasets and their labels |
