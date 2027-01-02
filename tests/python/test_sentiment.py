"""The sentiment application, against a stand-in for the platform."""

import json

import httpx
import pytest

from fastapi.testclient import TestClient

ROBERTA = "cardiffnlp/twitter-roberta-base-sentiment-latest"
QWEN = "qwen/qwen3-0.6b"


class Platform:
    """Models by (type, name). Each output is ready at the second request."""

    def __init__(self):
        self.models = [("text-embedding", QWEN), ("text-eval", ROBERTA), ("instruct", QWEN), ("tts", "acme/voice")]
        self.result = {"scores": [{"label": "negative", "score": 0.1}, {"label": "neutral", "score": 0.2}, {"label": "positive", "score": 0.7}]}
        self.status = "complete"
        self.refusal = None
        self.requests, self.polls = [], 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/models":
            return httpx.Response(200, json=[{"type": t, "name": n} for t, n in self.models])
        if request.method == "POST":
            if self.refusal:
                return httpx.Response(409, json={"status": "error", "message": self.refusal})
            return httpx.Response(200, headers={"location": "/outputs/1"}, json={"message_id": "1"})
        self.polls += 1
        if self.polls < 2 or self.status == "queued":
            return httpx.Response(202, json={"status": "queued"})
        return httpx.Response(200, json={"status": self.status, "result": self.result})

    @property
    def submitted(self) -> httpx.Request:
        return next(r for r in self.requests if r.method == "POST")


@pytest.fixture
def platform():
    return Platform()


@pytest.fixture
def client(load, platform):
    main = load("sentiment")
    main.POLL_INTERVAL, main.WAIT = 0, 0.2

    with TestClient(main.app) as client:
        main.app.state.platform = httpx.AsyncClient(base_url="http://platform", transport=httpx.MockTransport(platform))
        yield client


def ask(client, **body):
    return client.post("/sentiment", json={"text": "The battery lasts all day.", **body})


def reply(text):
    return {"choices": [{"role": "assistant", "content": text}]}


def test_a_classifier_returns_label_and_scores(client, platform):
    assert ask(client).json() == {
        "label": "positive", "scores": {"negative": 0.1, "neutral": 0.2, "positive": 0.7}, "model": ROBERTA,
    }
    assert platform.submitted.url.path == f"/models/text-eval/{ROBERTA}"


def test_a_classifier_with_two_labels(client, platform):
    platform.result = {"scores": [{"label": "NEGATIVE", "score": 0.9}, {"label": "POSITIVE", "score": 0.1}]}
    answer = ask(client).json()
    assert (answer["label"], answer["scores"]["neutral"]) == ("negative", 0)


@pytest.mark.parametrize("text", ["positive", "Positive.", " **POSITIVE** \n", '"positive"'])
def test_a_language_model_returns_a_label_only(client, platform, text):
    platform.result = reply(text)
    assert ask(client, model=QWEN).json() == {"label": "positive", "scores": None, "model": QWEN}


@pytest.mark.parametrize("text", ["mostly positive", "positive or neutral", "happy", "", None])
def test_any_other_answer_is_an_error(client, platform, text):
    platform.result = reply(text)
    assert ask(client, model=QWEN).status_code == 422


def test_a_classifier_with_other_labels_is_an_error(client, platform):
    platform.result = {"scores": [{"label": "toxic", "score": 0.9}]}
    assert ask(client).status_code == 422


def test_the_type_is_that_of_a_suitable_model(client, platform):
    platform.result = reply("neutral")
    ask(client, model=QWEN.upper())
    assert platform.submitted.url.path == f"/models/instruct/{QWEN}"


@pytest.mark.parametrize("model", ["acme/voice", "no/one"])
def test_no_suitable_model(client, model):
    assert ask(client, model=model).status_code == 404


def test_requests_are_for_the_user_and_the_application(client, platform):
    client.post("/sentiment", json={"text": "x"}, headers={"X-User-Id": "ed"})
    assert platform.submitted.headers["x-user-id"] == "ed"
    assert json.loads(platform.submitted.content) == {"text": "x", "application_id": "sentiment"}


def test_a_model_that_is_not_ready(client, platform):
    platform.status = "queued"
    assert ask(client).status_code == 503


def test_a_model_that_failed(client, platform):
    platform.refusal = "did not fit on GPU"
    answer = ask(client)
    assert (answer.status_code, answer.json()["detail"]) == (409, "did not fit on GPU")


def test_the_published_type_has_three_labels(client):
    document = client.get("/openapi.json").json()
    assert document["components"]["schemas"]["Label"]["enum"] == ["negative", "neutral", "positive"]
    answer = document["paths"]["/sentiment"]["post"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert answer == {"$ref": "#/components/schemas/Sentiment"}


def test_the_default_model_is_the_declared_one(load):
    import tomllib
    from conftest import ROOT
    declared = tomllib.loads((ROOT / "sentiment/marigold.toml").read_text())["aliases"]["model"]
    assert load("sentiment").DEFAULT_MODEL == declared
