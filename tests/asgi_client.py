"""A tiny GET client for ASGI apps, so tests need no extra dependency (no httpx)."""
import asyncio
from urllib.parse import unquote


def get(app, target):
    """GET `target` (path with optional ?query). Returns (status, headers, body bytes)."""
    path, _, query = target.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": unquote(path),
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
        "root_path": "",
    }
    sent = []
    request_sent = []

    async def receive():
        if not request_sent:
            request_sent.append(True)
            return {"type": "http.request", "body": b"", "more_body": False}
        # Like a real open connection: wait until the app is done (and cancels us).
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], headers, body


def get_text(app, target):
    status, headers, body = get(app, target)
    return status, headers, body.decode("utf-8")
