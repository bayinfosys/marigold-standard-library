"""The fetch application, against a stand-in for the internet."""

import asyncio
import hashlib

import httpx
import pytest

from fastapi.testclient import TestClient

A, B = "https://a.test/file", "https://b.test/file"
SMALL = b"prompt,answer\nCapital of France?,Paris\n"


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class Web:
    """Answers each address with a list of answers, the last one for good."""

    def __init__(self):
        self.answers, self.asked = {}, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.asked.append(url)
        answers = self.answers[url]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]

        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, bytes):
            return httpx.Response(200, content=answer, headers={"content-type": "text/csv"})
        status, headers, content = answer
        return httpx.Response(status, headers=headers, content=content)


@pytest.fixture
def internet():
    return Web()


@pytest.fixture
def client(load, internet, monkeypatch):
    main = load("fetch")

    async def no_wait(seconds):
        pass

    with TestClient(main.app) as client:
        main.app.state.web = main.web(transport=httpx.MockTransport(internet))
        monkeypatch.setattr(main.asyncio, "sleep", no_wait)
        client.main = main
        yield client


def ask(client, *urls, content=None):
    return client.post("/fetch", json={"urls": urls, "sha256": None if content is None else sha256(content)})


def test_a_file_is_passed_on(client, internet):
    internet.answers = {A: [SMALL]}
    answer = ask(client, A, content=SMALL)

    assert (answer.status_code, answer.content) == (200, SMALL)
    assert answer.headers["content-type"] == "text/csv"
    assert answer.headers["content-length"] == str(len(SMALL))
    assert answer.headers["content-disposition"] == "attachment"


@pytest.mark.parametrize("extra", [-1, 0, 1])
def test_a_file_of_any_length(client, internet, extra):
    content = bytes(range(256)) * (3 * client.main.BLOCK // 256)
    content = content[:extra] if extra < 0 else content + b"x" * extra
    internet.answers = {A: [content]}
    assert ask(client, A, content=content).content == content


def test_an_empty_file(client, internet):
    internet.answers = {A: [b""]}
    answer = ask(client, A, content=b"")
    assert (answer.status_code, answer.content) == (200, b"")


def test_a_server_that_fails_is_tried_again(client, internet):
    internet.answers = {A: [(503, {}, b""), httpx.ConnectError("no route"), SMALL]}
    assert ask(client, A).content == SMALL
    assert internet.asked == [A, A, A]


def test_the_next_address_is_used(client, internet):
    internet.answers = {A: [(404, {}, b"")], B: [SMALL]}
    assert ask(client, A, B).content == SMALL
    assert internet.asked == [A, B]


def test_a_small_file_that_is_wrong_gives_way_to_the_next_address(client, internet):
    internet.answers = {A: [b"<html>Down for repairs</html>"], B: [SMALL]}
    assert ask(client, A, B, content=SMALL).content == SMALL


def test_every_address_is_named_when_none_works(client, internet):
    internet.answers = {A: [(404, {}, b"")], B: [httpx.ConnectError("no route")]}
    answer = ask(client, A, B)

    assert answer.status_code == 502
    assert f"{A}: answered HTTP 404" in answer.json()["detail"]
    assert f"{B}: no route" in answer.json()["detail"]
    assert internet.asked == [A, B, B, B]


def test_a_large_file_that_is_wrong_never_arrives_whole(client, internet):
    content = b"x" * (3 * client.main.BLOCK)
    internet.answers = {A: [content]}
    received = b""

    with pytest.raises(client.main.Unusable, match="has sha256"):
        with client.stream("POST", "/fetch", json={"urls": [A], "sha256": sha256(b"other")}) as answer:
            for block in answer.iter_bytes():
                received += block

    assert len(received) < len(content)


def test_redirects_are_followed_over_https_alone(client, internet):
    internet.answers = {A: [(302, {"location": B}, b"")], B: [SMALL]}
    assert ask(client, A).content == SMALL

    internet.answers = {A: [(302, {"location": "http://api:8000/models"}, b"")]}
    answer = ask(client, A)
    assert answer.status_code == 502 and "not https" in answer.json()["detail"]
    assert "http://api:8000/models" not in internet.asked


@pytest.mark.parametrize("body", [
    {"urls": ["http://a.test/file"]},
    {"urls": ["file:///etc/passwd"]},
    {"urls": []},
    {"urls": [A], "sha256": "abc"},
])
def test_what_cannot_be_asked(client, internet, body):
    assert client.post("/fetch", json=body).status_code == 422
    assert internet.asked == []


def test_a_silent_server_leaves_time_for_the_next(client, internet, monkeypatch):
    async def web(request):
        if str(request.url) == A:
            await asyncio.Event().wait()
        return httpx.Response(200, content=SMALL)

    monkeypatch.setattr(client.main, "DEADLINE", 0.4)
    client.main.app.state.web = client.main.web(transport=httpx.MockTransport(web))

    assert ask(client, A, B).content == SMALL
    answer = ask(client, A)
    assert answer.status_code == 502 and f"{A}: did not answer in time" in answer.json()["detail"]
