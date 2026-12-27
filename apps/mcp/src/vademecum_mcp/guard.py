"""What every request to the gateway meets before any route does (ADR 0047).

The gateway is the only process the internet can reach. A request has to name one
of this server's own hosts and send no more than its route could need, so that
nobody can fill the memory without signing in. Every response tells the browser
to load nothing from elsewhere and to let no other site frame the page. Pages
with a stricter policy of their own keep it.
"""

from __future__ import annotations

import base64
from contextlib import suppress
from urllib.parse import parse_qs, urlencode, urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from vademecum.config import is_loopback

from .config import MCP_PATH

FORM_BYTES = 64 * 1024                 # signing in, registering an assistant, exchanging a token
JSON_BYTES = 2 * 1024 * 1024           # one tool call, one bundle, one source
UPLOAD_BYTES = 11 * 1024 * 1024        # a director's document, 10 MB at most, in its envelope
UPLOAD_PATH = "/api/director/extract"
TOO_MUCH = "That is more than this address accepts."
TOKEN_PATHS = frozenset({"/token", "/revoke"})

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
        if scope["path"] == MCP_PATH + "/":             # Pasted into an assistant with a slash at the end.
            scope = {**scope, "path": MCP_PATH, "raw_path": MCP_PATH.encode()}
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
        elif scope["method"] == "POST" and scope["path"] in TOKEN_PATHS:
            try:
                whole = await _named(scope, counted)
            except HTTPException:
                await _refusal(TOO_MUCH, 413)(scope, receive, dressed)
            else:
                await self.answer(scope, whole, dressed)
        else:
            await self.answer(scope, counted, dressed)

    async def answer(self, scope: Scope, receive: Receive, send: Send) -> None:
        with suppress(ClientDisconnect):                # Someone who hung up halfway needs no answer and no page in the log.
            await self.app(scope, receive, send)


async def _named(scope: Scope, receive: Receive) -> Receive:
    """The same request, with the assistant's own id in the form.

    An assistant may give its id and secret in the header alone, and one without a secret may sign
    out without mentioning one. Both are standard. The library refuses both, so they are filled in.
    """
    body, message = b"", {"more_body": True}
    while message.get("more_body"):
        message = await receive()
        body += message.get("body", b"")
    if message["type"] == "http.request":                       # Not when the assistant hung up halfway.
        form, absent = parse_qs(body, keep_blank_values=True), {}
        if b"client_id" not in form and (client := _in_header(Headers(scope=scope).get("authorization", ""))):
            absent["client_id"] = client
        if b"client_secret" not in form and scope["path"] == "/revoke":
            absent["client_secret"] = ""
        message = {"type": "http.request", "body": b"&".join(filter(None, (body, urlencode(absent).encode())))}
    once = iter([message])

    async def whole() -> Message:
        return next(once, None) or await receive()

    return whole


def _in_header(authorization: str) -> str:
    kind, _, given = authorization.partition(" ")
    try:
        pair = base64.b64decode(given, validate=True).decode() if kind.lower() == "basic" else ""
    except ValueError:
        return ""
    return pair.partition(":")[0]


def _refusal(text: str, status: int) -> PlainTextResponse:
    return PlainTextResponse(text, status_code=status, headers={"Cache-Control": "no-store", "Connection": "close"})
