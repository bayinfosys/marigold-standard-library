"""models: the models of a Marigold host, as four operations.

    list      which models there are
    describe  what one model takes
    request   send a model work; returns an id
    result    what came of it

They suit every model type, including types added to the platform later,
because the fields a model takes are read from the platform. An
operation's docstring is what an agent reads when it chooses a tool.
"""

import asyncio
import os
import time

from contextlib import asynccontextmanager
from urllib.parse import quote

import httpx

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field

PLATFORM = os.environ.get("MARIGOLD_API_BASE", "http://localhost:8000")
APPLICATION_ID = os.environ.get("MARIGOLD_APPLICATION_ID", "models")

# Seconds that result waits for work to end before it answers "not yet".
# An agent left to ask again at once would spend its turns asking. The
# platform gives an application 30 seconds to answer.
WAIT = 20
POLL_INTERVAL = 0.5

# Request fields that this application or the platform fills in.
HIDDEN_FIELDS = ("model", "application_id", "encrypt")


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(base_url=PLATFORM, timeout=10) as client:
        app.state.platform = client
        yield


app = FastAPI(title="models", lifespan=lifespan)


class Model(BaseModel):
    type: str = Field(description="What kind of model it is, such as instruct or txt2img.")
    name: str
    description: str = ""
    problem: str | None = Field(None, description="Why the model cannot be used, when it cannot.")


class ModelList(BaseModel):
    models: list[Model]


class Description(Model):
    input: dict | None = Field(description="JSON Schema of the input that request takes.")


class Work(BaseModel):
    type: str = Field(description="The model's type, from list.")
    name: str = Field(description="The model's name, from list.")
    input: dict = Field(description="The fields that describe gives for this model.")


class Accepted(BaseModel):
    id: str = Field(description="Give this to result.")


async def platform(method: str, path: str, user: str | None, **options) -> httpx.Response:
    """One call to the platform, acting for the caller's user. A refusal
    is passed on in the platform's words, which say what to change."""
    headers = {"X-User-Id": user} if user else {}

    try:
        response = await app.state.platform.request(method, path, headers=headers, **options)
    except httpx.TransportError as e:
        raise HTTPException(502, f"the platform is not answering: {type(e).__name__}") from None

    if response.status_code >= 400:
        try:
            body = response.json()
        except ValueError:
            raise HTTPException(response.status_code, response.text) from None
        raise HTTPException(response.status_code, body.get("message") or body.get("detail") or body)

    return response


def model_path(model_type: str, name: str) -> str:
    return f"/models/{quote(model_type, safe='')}/{quote(name)}"


def summary(entry: dict) -> dict:
    return {
        "type": entry["type"],
        "name": entry["name"],
        "description": entry.get("description", ""),
        "problem": entry.get("failed_reason"),
    }


def input_schema(request: dict | None) -> dict | None:
    """The platform's request schema, without the fields a caller leaves
    alone and the definitions that only those fields use."""
    if request is None:
        return None

    schema = {
        **request,
        "properties": {k: v for k, v in request["properties"].items() if k not in HIDDEN_FIELDS},
    }
    definitions = schema.pop("$defs", {})
    used, waiting = {}, [schema]

    while waiting:
        node = waiting.pop()

        if isinstance(node, list):
            waiting += node
        elif isinstance(node, dict):
            name = str(node.get("$ref", "")).removeprefix("#/$defs/")

            if name in definitions and name not in used:
                used[name] = definitions[name]
                waiting.append(definitions[name])

            waiting += node.values()

    return {**schema, "$defs": used} if used else schema


@app.get("/models", operation_id="list", summary="List models")
async def list_models(type: str | None = None, x_user_id: str | None = Header(None)) -> ModelList:
    """List the AI models on this host. Give a type, such as instruct
    (chat), txt2img (text to image), tts (text to speech) or
    text-embedding, to see the models of that type alone."""
    path = f"/models/{quote(type, safe='')}" if type else "/models"
    entries = (await platform("GET", path, x_user_id)).json()
    return ModelList(models=[summary(entry) for entry in entries])


@app.get("/models/{type}/{name:path}", operation_id="describe", summary="Describe a model")
async def describe(type: str, name: str, x_user_id: str | None = Header(None)) -> Description:
    """What one model does and the input it takes. Read this before
    sending the model a request."""
    entry = (await platform("GET", model_path(type, name), x_user_id)).json()
    return Description(**summary(entry), input=input_schema(entry["request"]))


@app.post("/requests", operation_id="request", summary="Send a model work")
async def request(work: Work, x_user_id: str | None = Header(None)) -> Accepted:
    """Send a model work and get an id for it at once. The work runs in
    the background; pass the id to result to collect what it made. The
    same input to the same model gives the same id and a stored result:
    for a fresh one, put a new value in the input's nonce."""
    body = {k: v for k, v in work.input.items() if k not in HIDDEN_FIELDS}
    body["application_id"] = APPLICATION_ID

    response = await platform("POST", model_path(work.type, work.name), x_user_id, json=body)
    return Accepted(id=response.json()["message_id"])


@app.get("/results/{id}", operation_id="result", summary="Collect a result", response_model=None)
async def result(id: str, x_user_id: str | None = Header(None)) -> dict | Response:
    """The result of a request. An image comes back as an image; audio
    and video come back as an address on the platform. A status of
    queued or processing means it is still being worked on: call this
    again with the same id. The first request to a model takes longest,
    because the model has to load."""
    path = f"/outputs/{quote(id, safe='')}"
    deadline = time.monotonic() + WAIT

    while True:
        answer = (await platform("GET", path, x_user_id)).json()

        if answer["status"] in ("complete", "error") or time.monotonic() >= deadline:
            break

        await asyncio.sleep(POLL_INTERVAL)

    output = answer.get("result") or {}

    if answer["status"] == "error":
        return {"id": id, "status": "error", "error": output.get("error", "the model failed")}

    if answer["status"] != "complete":
        return {"id": id, "status": answer["status"]}

    files = output.get("outputs") or {}
    images = [field for field, ref in files.items() if ref["mimetype"].startswith("image/")]

    # Every model type has one binary field at most.
    if images:
        image = await platform("GET", f"{path}/{images[0]}", x_user_id)
        return Response(image.content, media_type=files[images[0]]["mimetype"])

    if files:
        output = {
            **output,
            "outputs": {
                field: {"address": f"{path}/{field}", "mimetype": ref["mimetype"]}
                for field, ref in files.items()
            },
        }

    return {"id": id, "status": "complete", "result": output}
