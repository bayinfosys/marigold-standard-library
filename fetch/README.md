# fetch

Files from the internet, for other applications. It passes a file on as
it arrives, and stores nothing.

| Operation | HTTP | Does |
|---|---|---|
| fetch | `POST /fetch` | returns the file at the first address that works |

The path is under `/apps/fetch/api`.

| Field | Meaning |
|---|---|
| `urls` | 1 to 10 `https://` addresses of the same file, tried in order |
| `sha256` | of the file, optional. An address whose file differs is not used |

```sh
marigold application install fetch
marigold application start fetch

curl -f -o LICENSE http://localhost:8000/apps/fetch/api/fetch \
  -H 'Content-Type: application/json' \
  -d '{"urls": ["https://raw.githubusercontent.com/bayinfosys/marigold/master/LICENSE"]}'
```

## Answers

| Answer | Means |
|---|---|
| 200, and the whole file | the file. With a `sha256`, it has been checked |
| 200, and the connection ends early | the download failed part way, or a large file has another sha256. Throw away what arrived, and ask again |
| 422 | the request is wrong: an address that is not https, or no address |
| 502 | no address gave the file. `detail` has the reason for each |

An HTTP client reports a connection that ends early as an error: curl
exits with 18, and httpx raises `RemoteProtocolError`. Files under
256 KB are checked before the answer begins, so a wrong one gives way to
the next address.

`Content-Type`, `Content-Length`, `ETag` and `Last-Modified` are the
server's own. The file is marked as an attachment, so that a browser
does not show it as a page of this host.

## Limits

- An address is tried up to 3 times when its server fails or does not
  answer. The answer has to begin within 25 seconds, and the addresses
  share that time.
- A redirect to anything but https is refused.
- Which addresses may be reached is for the host's network to decide.
  This application has no list of its own.
- It is not offered to agents as a tool. An agent that can ask for any
  address can also send out what it has read.

## In an application

```toml
[application]
requires = ["fetch>=0.0.4"]
```

```python
with httpx.stream(
    "POST", f"{os.environ['MARIGOLD_API_BASE']}/apps/fetch/api/fetch",
    json={"urls": [url], "sha256": sha256}, timeout=60,
) as answer:
    if answer.is_error:
        raise RuntimeError(answer.read().decode())
    for block in answer.iter_bytes():
        file.write(block)
```
