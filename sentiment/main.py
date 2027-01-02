"""sentiment: classifies a text as negative, neutral or positive.

    schema.py       request and response types
    inference.py    model types: requests, and reading of outputs
"""

import asyncio
import os

from contextlib import asynccontextmanager
from typing import Annotated
from urllib.parse import quote

import httpx

from fastapi import FastAPI, Header, HTTPException
from pydantic import ValidationError

from inference import Classifier, read_classifier
from schema import Sentiment, Text

PLATFORM = os.environ.get("MARIGOLD_API_BASE", "http://localhost:8000")
APPLICATION_ID = os.environ.get("MARIGOLD_APPLICATION_ID", "sentiment")

# As [aliases] in marigold.toml.
DEFAULT_MODEL = "cardiffnlp/twitter-roberta-base-sentiment-latest"

# Seconds to wait for the model. The platform's limit is 30.
WAIT = 25
POLL_INTERVAL = 0.05


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(base_url=PLATFORM, timeout=10) as client:
        app.state.platform = client
        yield


app = FastAPI(title="sentiment", lifespan=lifespan)


async def platform(method: str, path: str, user: str | None, **options) -> httpx.Response:
    """Send a request to the platform for a user. Error responses are raised with their status."""
    try:
        response = await app.state.platform.request(
            method, path, headers={"X-User-Id": user} if user else {}, **options
        )
    except httpx.TransportError as e:
        raise HTTPException(503, f"the platform is not answering: {type(e).__name__}") from None

    if response.is_error:
        raise HTTPException(response.status_code, response.json().get("message", response.text))
    return response


async def find(name: str, user: str | None) -> Classifier:
    """Return the platform's model of this name. Raises 404 if there is none of a suitable type."""
    for entry in (await platform("GET", "/models", user)).json():
        if entry["name"] == name.lower():
            try:
                return read_classifier(entry)
            except ValidationError:
                continue
    raise HTTPException(404, f"no text-eval or instruct model '{name}' on the platform")


async def run(model: Classifier, text: str, user: str | None) -> dict:
    """Return the model's output. Raises 503 when it is not ready in time; a repeated request resumes."""
    body = {**model.request(text), "application_id": APPLICATION_ID}
    job = await platform("POST", f"/models/{model.type}/{quote(model.name)}", user, json=body)
    end = asyncio.get_running_loop().time() + WAIT

    while asyncio.get_running_loop().time() < end:
        output = await platform("GET", job.headers["location"], user)
        if output.status_code == 200:
            break
        await asyncio.sleep(POLL_INTERVAL)
    else:
        raise HTTPException(503, f"'{model.name}' is loading or busy; repeat the request", {"Retry-After": "5"})

    answer = output.json()
    if answer["status"] == "error":
        raise HTTPException(500, answer["result"].get("error", "the model failed"))
    return answer["result"]


@app.post("/sentiment", tags=["read"], responses={
    404: {"description": "No model of this name, or not of a suitable type."},
    422: {"description": "Invalid request, or a model output that is not a sentiment."},
    503: {"description": "The model is loading or busy. Repeat the request."},
})
async def sentiment(body: Text, x_user_id: Annotated[str | None, Header(include_in_schema=False)] = None) -> Sentiment:
    """Classify the sentiment of a text as negative, neutral or positive.

    Use for opinions and reviews. Returns one label for the whole text.
    """
    model = await find(body.model or DEFAULT_MODEL, x_user_id)
    result = await run(model, body.text, x_user_id)

    try:
        return model.read(result)
    except ValueError as e:         # includes ValidationError
        raise HTTPException(422, f"'{model.name}' did not return a sentiment: {e}") from None
