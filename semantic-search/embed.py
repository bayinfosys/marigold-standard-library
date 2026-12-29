"""Embeddings, from the platform's models."""

import asyncio
import json
import logging
import os
import time

from urllib.parse import quote

import httpx

import store

PLATFORM = os.environ.get("MARIGOLD_API_BASE", "http://localhost:8000")
APPLICATION_ID = os.environ.get("MARIGOLD_APPLICATION_ID", "semantic-search")

POLL_INTERVAL = 0.2

# Texts and images sent to the platform together. It queues them for the
# model.
BATCH = 32

# Seconds between looks for waiting items, and before asking again for a
# model that would not answer.
IDLE = 1
RETRY = 30

logger = logging.getLogger("uvicorn.error")


class Unavailable(Exception):
    """The platform gives no embedding now, and may later."""


class Refused(Exception):
    """The model cannot embed this."""


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=PLATFORM, timeout=10)


async def embed(platform: httpx.AsyncClient, type: str, model: str, input: str) -> str:
    """The vector of a text, or of an image in base64, written as Postgres
    reads it. type is the platform's: text-embedding or image-embedding."""
    try:
        answer = await platform.post(
            f"/models/{type}/{quote(model)}",
            json={"input": input, "application_id": APPLICATION_ID},
        )

        if answer.status_code != 200:
            raise Unavailable(f"the platform refused '{model}': {answer.text}")

        while True:
            output = await platform.get(answer.headers["location"])
            body = output.json()

            if output.status_code == 200:
                break
            if output.status_code != 202:
                raise Unavailable(f"the platform lost the work: {output.text}")

            await asyncio.sleep(POLL_INTERVAL)
    except httpx.TransportError as e:
        raise Unavailable(f"the platform is not answering: {type(e).__name__}") from None

    result = body.get("result") or {}

    if body["status"] == "error":
        raise Refused(result.get("error", "the model failed"))

    return "[" + ",".join(map(str, result["embedding"])) + "]"


class Indexer:
    """Makes the embeddings that items wait for, in the background.

    The items are its queue, so it carries on where it was when the
    application starts again. A model that will not answer is left to
    rest, and the others go on.
    """

    def __init__(self, platform: httpx.AsyncClient):
        self.platform = platform
        self.resting: dict[str, tuple[float, str]] = {}     # "type model" -> (until, why)
        self._new = asyncio.Event()

    def wake(self) -> None:
        self._new.set()

    def problem(self, type: str, model: str) -> str | None:
        """Why this model is making no embeddings, if it is not."""
        return self.resting.get(f"{type} {model}", (0, None))[1]

    async def _one(self, work: dict) -> None:
        type, model = work["type"], work["model"]
        embedding = error = ""

        try:
            embedding = await embed(self.platform, type, model, work["input"])
        except Refused as e:
            error = str(e)
        except Unavailable as e:
            self.resting[f"{type} {model}"] = (time.monotonic() + RETRY, str(e))
            logger.warning("no embeddings for %d s: %s", RETRY, e)
            return

        self.resting.pop(f"{type} {model}", None)

        async with await store.connect() as connection:
            await store.run(
                connection,
                "embedding_create_text" if type == "text-embedding" else "embedding_create_image",
                embedding=embedding, error=error, model=model,
                collection=work["collection"], id=work["id"], hash=work["hash"],
            )

    async def round(self) -> int:
        """Make one batch of embeddings; how many it held."""
        now = time.monotonic()
        resting = [name for name, (until, _) in self.resting.items() if until > now]

        async with await store.connect() as connection:
            batch = await store.run(
                connection, "embeddings_read_waiting", limit=BATCH, resting=json.dumps(resting)
            )

        await asyncio.gather(*map(self._one, batch))
        return len(batch)

    async def run(self) -> None:
        while True:
            self._new.clear()

            try:
                if await self.round():
                    continue
                wait = IDLE
            except Exception:
                logger.exception("embedding stopped, trying again in %d s", RETRY)
                wait = RETRY

            try:
                await asyncio.wait_for(self._new.wait(), wait)
            except asyncio.TimeoutError:
                pass
