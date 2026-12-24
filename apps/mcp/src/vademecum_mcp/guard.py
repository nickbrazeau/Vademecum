"""What every request to the gateway meets before any route does (ADR 0047).

The gateway is the only process the internet can reach. A request has to name one
of this server's own hosts and send no more than its route could need, so that
nobody can fill the memory without signing in. Every response tells the browser
to load nothing from elsewhere and to let no other site frame the page. Pages
with a stricter policy of their own keep it.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from vademecum.config import is_loopback

from .config import MCP_PATH

FORM_BYTES = 64 * 1024                 # signing in, registering an assistant, exchanging a token
JSON_BYTES = 2 * 1024 * 1024           # one tool call, one bundle, one source
UPLOAD_BYTES = 11 * 1024 * 1024        # a director's document, 10 MB at most, in its envelope
UPLOAD_PATH = "/api/director/extract"
TOO_MUCH = "That is more than this address accepts."

HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
    "X-Robots-Tag": "noindex",
}


class Guard:
    """No `Cross-Origin-Opener-Policy`: an assistant opens the consent page in a window it must hear back from."""

    def __init__(self, app: ASGIApp, *, hosts: frozenset[str], public_url: str, pilot: bool) -> None:
        self.app, self.hosts, self.pilot = app, hosts, pilot
        self.headers = dict(HEADERS)
        address = urlsplit(public_url)
        if address.scheme == "https" and not is_loopback(address.hostname or ""):
            self.headers["Strict-Transport-Security"] = "max-age=31536000"

    def largest(self, path: str) -> int | None:
        if not path.startswith("/api/"):
            return JSON_BYTES if path == MCP_PATH else FORM_BYTES
        if self.pilot:
            return UPLOAD_BYTES if path == UPLOAD_PATH else JSON_BYTES
        return None  # The owner's own copy takes files up to the API's limit.

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        sent = Headers(scope=scope)
        limit, taken = self.largest(scope["path"]), 0
        declared, refused = sent.get("content-length", ""), False

        async def dressed(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self.headers.items():
                    headers.setdefault(name, value)
            await send(message)

        async def counted() -> Message:
            nonlocal taken, refused
            message = await receive()
            taken += len(message.get("body", b""))
            if limit is None or taken <= limit:
                return message
            if refused:                       # Already said so. The rest is let go unread.
                return {**message, "body": b""} if message["type"] == "http.request" else message
            refused = True
            raise HTTPException(413, TOO_MUCH)

        # A mismatch is refused before anything is read, and a missing header is a mismatch (ADR 0002).
        if sent.get("host", "").strip().lower() not in self.hosts:
            await _refusal("Invalid Host header", 421)(scope, receive, dressed)
        elif limit is not None and declared.isdigit() and int(declared) > limit:
            await _refusal(TOO_MUCH, 413)(scope, receive, dressed)
        else:
            await self.app(scope, counted, dressed)


def _refusal(text: str, status: int) -> PlainTextResponse:
    return PlainTextResponse(text, status_code=status, headers={"Cache-Control": "no-store", "Connection": "close"})
