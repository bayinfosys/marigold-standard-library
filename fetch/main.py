"""fetch: files from the internet, for other applications.

One operation. It passes a file on as it arrives, and stores nothing.

The answer begins once a block of the file is in hand, and stays one
block behind the download. A small file is therefore whole and checked
before anything is said of it. A large one that turns out to be wrong is
cut off before its last block, so the caller never has all of it.
"""

import asyncio
import hashlib

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

# Times each address is tried, when its server fails or does not answer.
TRIES = 3

# Seconds to find an address that works. The platform gives an
# application 30 seconds to answer, and the same between two blocks.
DEADLINE = 25
TIMEOUT = httpx.Timeout(25, connect=8)

BLOCK = 256 * 1024

# What is said of the file, as its server says it.
PASSED_ON = ("content-type", "etag", "last-modified")


class Unusable(Exception):
    """An address did not give the file."""

    def __init__(self, reason: str, again: bool = False):
        super().__init__(reason)
        self.again = again          # whether another try may go better


async def https_alone(request: httpx.Request):
    """Applies to each redirect as well as to the first address."""
    if request.url.scheme != "https":
        raise Unusable(f"leads to {request.url.scheme}://{request.url.host}, which is not https")


def web(**options) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        # The file as it is stored: its sha256 is of those bytes.
        headers={"User-Agent": "marigold-fetch", "Accept-Encoding": "identity"},
        event_hooks={"request": [https_alone]},
        follow_redirects=True,
        timeout=TIMEOUT,
        **options,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with web() as client:
        app.state.web = client
        yield


app = FastAPI(title="fetch", lifespan=lifespan)

Address = Annotated[str, Field(pattern=r"^https://[^\s/]", max_length=4096)]


class File(BaseModel):
    urls: list[Address] = Field(
        min_length=1, max_length=10,
        description="Addresses of the same file, all https. The first that works is used.",
    )
    sha256: str | None = Field(
        None, pattern="^[0-9a-f]{64}$",
        description="Of the file. One that differs is refused, and the next address is tried.",
    )


class Download:
    """A file on its way from one address."""

    def __init__(self, response: httpx.Response, sha256: str | None):
        self.response, self.sha256 = response, sha256
        self.source = response.aiter_bytes(BLOCK)
        self.digest = hashlib.sha256()
        self.held: bytes | None = None

    async def next(self) -> bytes | None:
        """The next block, or None at the end of a file that is right."""
        try:
            block = await anext(self.source, None)
        except httpx.HTTPError as e:
            raise Unusable(f"stopped part way: {describe(e)}", again=True) from None

        if block is None and self.sha256 and self.digest.hexdigest() != self.sha256:
            raise Unusable(f"has sha256 {self.digest.hexdigest()}")
        if block is not None:
            self.digest.update(block)
        return block

    async def begin(self):
        """Take the first block, and look past it."""
        self.held = await self.next()
        self.ahead = await self.next() if self.held is not None else None

    async def blocks(self) -> AsyncIterator[bytes]:
        """The file, for the caller. An error here ends the connection,
        which is how the caller learns that the file is not whole."""
        try:
            while self.held is not None:
                yield self.held
                self.held = self.ahead
                self.ahead = await self.next() if self.held is not None else None
        except Unusable as e:
            raise Unusable(f"{self.response.url} {e}") from None
        finally:
            await self.response.aclose()

    @property
    def headers(self) -> dict[str, str]:
        given = self.response.headers
        headers = {name: given[name] for name in PASSED_ON if name in given}

        if "content-length" in given and "content-encoding" not in given:
            headers["content-length"] = given["content-length"]

        # The platform's address is not the file's: a browser saves what
        # it is given, and never shows it as a page of this host.
        return {**headers, "content-disposition": "attachment", "x-content-type-options": "nosniff"}


def describe(error: httpx.HTTPError) -> str:
    return str(error) or type(error).__name__


async def start(url: str, sha256: str | None) -> Download:
    """Ask one address once."""
    client = app.state.web

    try:
        response = await client.send(client.build_request("GET", url), stream=True)
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        raise Unusable(str(e) or type(e).__name__, again=isinstance(e, httpx.TransportError)) from None

    try:
        if response.status_code != 200:
            again = response.status_code >= 500 or response.status_code in (408, 429)
            raise Unusable(f"answered HTTP {response.status_code}", again)

        download = Download(response, sha256)
        await download.begin()
        return download
    except BaseException:
        await response.aclose()
        raise


@app.post("/fetch", operation_id="fetch", summary="Fetch a file", response_class=StreamingResponse, tags=["read"])
async def fetch(file: File) -> StreamingResponse:
    """Returns the file at the first address that works. With a sha256,
    an answer that arrives whole is the right file; one that turns out
    wrong is cut off before its end."""
    problems: dict[str, str] = {}
    left = list(dict.fromkeys(file.urls))
    clock = asyncio.get_running_loop().time
    end = clock() + DEADLINE

    for attempt in range(TRIES):
        if attempt and left:
            await asyncio.sleep(attempt)

        # Each address has its share of the time that is left, so a silent
        # one leaves some for the rest.
        for waiting, url in zip(range(len(left), 0, -1), list(left)):
            try:
                async with asyncio.timeout_at(clock() + (end - clock()) / waiting):
                    download = await start(url, file.sha256)
            except TimeoutError:
                problems.setdefault(url, "did not answer in time")
            except Unusable as e:
                problems[url] = str(e)
                if not e.again:
                    left.remove(url)
            else:
                return StreamingResponse(download.blocks(), headers=download.headers)

    raise HTTPException(502, "no address gave the file. " + "; ".join(
        f"{url}: {problem}" for url, problem in problems.items()
    ))
