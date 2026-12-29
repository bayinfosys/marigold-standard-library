"""The models application, against a stand-in for the platform's API."""

import json

import httpx
import pytest

from fastapi.testclient import TestClient

NAME = "acme/tiny-chat"
ENTRY = {"type": "instruct", "name": NAME, "description": "", "failed_reason": None}

REQUEST = {
    "type": "object",
    "required": ["messages"],
    "properties": {
        "model": {"type": "string"},
        "application_id": {"type": "string"},
        "encrypt": {"$ref": "#/$defs/Encryption"},
        "seed": {"type": "integer"},
        "messages": {"type": "array", "items": {"$ref": "#/$defs/Message"}},
    },
    "$defs": {
        "Encryption": {"type": "object"},
        "Message": {"type": "object", "properties": {"role": {"$ref": "#/$defs/Role"}}},
        "Role": {"type": "string"},
    },
}


class Platform:
    """Answers by (method, path) and keeps what it was sent."""

    def __init__(self):
        self.answers = {
            ("GET", "/models"): (200, [ENTRY, {**ENTRY, "type": "tts", "name": "acme/voice"}]),
            ("GET", "/models/instruct"): (200, [ENTRY]),
            ("GET", f"/models/instruct/{NAME}"): (200, {**ENTRY, "request": REQUEST}),
            ("POST", f"/models/instruct/{NAME}"): (200, {"message_id": "abc"}),
        }
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body = self.answers.get(
            (request.method, request.url.path), (404, {"message": "no such model"})
        )

        if isinstance(body, bytes):
            return httpx.Response(status, content=body)
        return httpx.Response(status, json=body)


@pytest.fixture
def platform():
    return Platform()


@pytest.fixture
def client(load, platform):
    main = load("models")
    main.WAIT = 0

    with TestClient(main.app) as client:
        main.app.state.platform = httpx.AsyncClient(
            base_url="http://platform", transport=httpx.MockTransport(platform)
        )
        yield client


def test_the_four_operations_are_the_tools(client):
    paths = client.get("/openapi.json").json()["paths"]
    ids = {operation["operationId"] for path in paths.values() for operation in path.values()}
    assert ids == {"list", "describe", "request", "result"}


def test_list(client):
    names = [m["name"] for m in client.get("/models").json()["models"]]
    assert names == [NAME, "acme/voice"]

    names = [m["name"] for m in client.get("/models?type=instruct").json()["models"]]
    assert names == [NAME]


@pytest.mark.parametrize("name", [NAME, NAME.replace("/", "%2F")])
def test_describe_leaves_out_what_a_caller_leaves_alone(client, name):
    schema = client.get(f"/models/instruct/{name}").json()["input"]
    assert set(schema["properties"]) == {"seed", "messages"}
    assert set(schema["$defs"]) == {"Message", "Role"}


def test_request_acts_for_the_caller(client, platform):
    body = {"type": "instruct", "name": NAME, "input": {"messages": [], "model": "another"}}
    answer = client.post("/requests", json=body, headers={"X-User-Id": "ed"})
    assert answer.json() == {"id": "abc"}

    sent = platform.requests[-1]
    assert json.loads(sent.content) == {"messages": [], "application_id": "models"}
    assert sent.headers["x-user-id"] == "ed"


def test_a_refusal_keeps_the_platforms_words(client):
    answer = client.get("/models/instruct/nobody/nothing")
    assert (answer.status_code, answer.json()["detail"]) == (404, "no such model")


def test_result_not_ready(client, platform):
    platform.answers["GET", "/outputs/abc"] = (202, {"status": "queued"})
    assert client.get("/results/abc").json() == {"id": "abc", "status": "queued"}


def test_result_text(client, platform):
    output = {"choices": ["hello"]}
    platform.answers["GET", "/outputs/abc"] = (200, {"status": "complete", "result": output})
    assert client.get("/results/abc").json()["result"] == output


def test_result_error(client, platform):
    platform.answers["GET", "/outputs/abc"] = (
        200, {"status": "error", "result": {"error": "out of memory"}},
    )
    answer = client.get("/results/abc").json()
    assert (answer["status"], answer["error"]) == ("error", "out of memory")


def test_result_image(client, platform):
    output = {"outputs": {"image": {"path": "x.png", "mimetype": "image/png"}}}
    platform.answers["GET", "/outputs/abc"] = (200, {"status": "complete", "result": output})
    platform.answers["GET", "/outputs/abc/image"] = (200, b"png")

    answer = client.get("/results/abc")
    assert (answer.headers["content-type"], answer.content) == ("image/png", b"png")


def test_result_audio_is_an_address(client, platform):
    output = {"outputs": {"audio": {"path": "x.mp3", "mimetype": "audio/mpeg"}}}
    platform.answers["GET", "/outputs/abc"] = (200, {"status": "complete", "result": output})

    outputs = client.get("/results/abc").json()["result"]["outputs"]
    assert outputs == {"audio": {"address": "/outputs/abc/audio", "mimetype": "audio/mpeg"}}
