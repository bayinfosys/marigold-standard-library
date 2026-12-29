"""Embeddings, from the platform's text-embedding models."""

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

# Items sent to the platform together. It queues them for the one model.
BATCH = 32

# Seconds between looks for waiting items, and before asking again for a
# model that would not answer.
IDLE = 1
RETRY = 30

logger = logging.getLogger("uvicorn.error")


class Unavailable(Exception):
    """The platform gives no embedding now, and may later."""


class Refused(Exception):
    """The model cannot embed this text."""


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=PLATFORM, timeout=10)


async def embed(platform: httpx.AsyncClient, model: str, text: str) -> str:
    """The text's vector, written as Postgres reads it."""
    try:
        answer = await platform.post(
            f"/models/text-embedding/{quote(model)}",
            json={"input": text, "application_id": APPLICATION_ID},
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
    """Embeds waiting items in the background.

    The items without an embedding are its queue, so it carries on where
    it was when the application starts again. A model that will not
    answer is left to rest, and the others go on.
    """

    def __init__(self, platform: httpx.AsyncClient):
        self.platform = platform
        self.resting: dict[str, tuple[float, str]] = {}     # model -> (until, why)
        self._new = asyncio.Event()

    def wake(self) -> None:
        self._new.set()

    def problem(self, model: str) -> str | None:
        """Why this model's items are not being embedded, if they are not."""
        return self.resting[model][1] if model in self.resting else None

    async def _one(self, item: dict) -> None:
        embedding = error = ""

        try:
            embedding = await embed(self.platform, item["model"], item["text"])
        except Refused as e:
            error = str(e)
        except Unavailable as e:
            self.resting[item["model"]] = (time.monotonic() + RETRY, str(e))
            logger.warning("no embeddings for %d s: %s", RETRY, e)
            return

        self.resting.pop(item["model"], None)

        async with await store.connect() as connection:
            await store.run(
                connection, "item_update_embedding", embedding=embedding, error=error,
                collection=item["collection"], id=item["id"], content_hash=item["content_hash"],
            )

    async def round(self) -> int:
        """Embed one batch; how many items it held."""
        now = time.monotonic()
        resting = [model for model, (until, _) in self.resting.items() if until > now]

        async with await store.connect() as connection:
            items = await store.run(
                connection, "items_read_waiting", limit=BATCH, resting=json.dumps(resting)
            )

        await asyncio.gather(*map(self._one, items))
        return len(items)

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
