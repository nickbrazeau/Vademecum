"""ADR 0047: what a stranger on the internet can and cannot do to the gateway."""

from contextlib import aclosing

import anyio
import httpx
import pytest
from vademecum_mcp.auth import passphrase
from vademecum_mcp.auth import store as access
from vademecum_mcp.auth.store import AccessStore
from vademecum_mcp.desk import COOKIE
from vademecum_mcp.guard import FORM_BYTES, JSON_BYTES, UPLOAD_BYTES, UPLOAD_PATH, Guard

from tests.mcp_support import MCP_ORIGIN, PASSPHRASE
from tests.test_mcp_auth import pkce, register, start_authorization
from tests.test_mcp_desk import dist, gateway, sign_up  # noqa: F401 - fixtures
from tests.test_pilot_gateway import (  # noqa: F401 - fixtures
    ORIGIN,
    enroll,
    hosted,
    open_view,
    start_stack,
)

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("pilot", [True, False])
def test_hosted_gateway_keeps_idle_connections_longer_than_the_front_proxy(tmp_path, monkeypatch, pilot):
    import uvicorn
    from vademecum_mcp import main
    from vademecum_mcp.config import McpSettings

    options = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: options.update(kwargs))
    settings = McpSettings(data_dir=tmp_path, mcp_public_url=MCP_ORIGIN, tenancy="multi", pilot_enabled=pilot)
    assert main._serve_http(settings, tmp_path) == 0
    assert options["host"] == "127.0.0.1"
    if pilot:
        assert options["timeout_keep_alive"] > 90
    else:
        assert "timeout_keep_alive" not in options


async def test_a_request_bigger_than_its_route_needs_is_refused(hosted):  # noqa: F811
    web, store, _, _ = hosted

    async def pieces(size):
        for _ in range(size // 1000 + 1):
            yield b"a=" + b"b" * 998

    form = {"content-type": "application/x-www-form-urlencoded", **ORIGIN}
    for path in ("/login", "/consent", "/token", "/revoke", "/register"):
        assert (await web.post(path, content=b"x" * (FORM_BYTES + 1), headers=form)).status_code == 413
    for path in ("/login", "/consent"):                          # no length given: counted as it arrives
        assert (await web.post(path, content=pieces(FORM_BYTES), headers=form)).status_code == 413
    assert (await web.post("/login", content=b"a=" + b"x" * 1000, headers=form)).status_code == 200
    assert (await web.post("/mcp", content=b"x" * (JSON_BYTES + 1))).status_code == 413

    reader = await sign_up(web, store, "reader")
    enroll("reader")
    await open_view(reader)
    big = {"text": "x" * JSON_BYTES}
    assert (await reader.post("/api/flags", json=big, headers=ORIGIN)).status_code == 413
    # In this process the API is the one that meets the cut-off body, and calls it malformed.
    assert (await reader.post("/api/flags", content=pieces(JSON_BYTES), headers=ORIGIN)).status_code in (400, 413)
    assert (await reader.post("/api/flags", json={"text": "fits"}, headers=ORIGIN)).status_code == 201
    await reader.aclose()


async def test_an_odd_address_or_half_a_form_is_no_error_of_ours(gateway):  # noqa: F811
    web, store = gateway
    async with aclosing(await sign_up(web, store, "reader")) as reader:
        for path in ("/%00", "/assets/%00", "/" + "a" * 300):                    # No file can have such a name.
            assert (await web.get(path)).headers["location"] == "/login" and (await reader.get(path)).status_code == 200
        assert (await reader.get("/api/%00")).status_code == 404

    async def answer(message):
        assert message.get("status", 500) == 500             # Half a form is never taken for a whole one.

    for path in ("/login", "/consent", "/register", "/token", "/revoke"):
        arriving = iter(({"type": "http.request", "body": b"passphrase=ha", "more_body": True}, {"type": "http.disconnect"}))

        async def half():
            return next(arriving)

        headers = {"host": "127.0.0.1:8766", "origin": MCP_ORIGIN, "content-type": "application/x-www-form-urlencoded"}
        scope = {"type": "http", "method": "POST", "path": path, "query_string": b"", "client": ("203.0.113.9", 1),
                 "headers": [(name.encode(), value.encode()) for name, value in headers.items()]}
        await web._transport.app(scope, half, answer)        # What is raised here would be a page in the log each time.


def test_only_a_directors_document_may_be_large():
    pilot = Guard(None, hosts=frozenset(), public_url="https://desk.example.ts.net", pilot=True)
    assert pilot.largest(UPLOAD_PATH) == UPLOAD_BYTES > 10 * 1024 * 1024
    assert pilot.largest("/api/sources/folder-drop") == JSON_BYTES
    own = Guard(None, hosts=frozenset(), public_url=MCP_ORIGIN, pilot=False)
    assert own.largest("/api/piles/one/sources") is None and own.largest("/login") == FORM_BYTES
    assert "max-age" in pilot.headers["Strict-Transport-Security"] and "Strict-Transport-Security" not in own.headers


async def test_every_response_tells_the_browser_what_it_may_do(gateway):  # noqa: F811
    web, store = gateway
    browser = await sign_up(web, store, "reader")
    for client, path in ((web, "/health"), (web, "/api/flags"), (browser, "/"), (web, "/assets/main-abc123.js"), (web, "/nowhere")):
        headers = (await client.get(path)).headers
        policy = headers["content-security-policy"]
        assert "frame-ancestors 'none'" in policy and "default-src 'self'" in policy or path == "/nowhere", path
        assert "unsafe-inline" not in policy.split("style-src")[0] and "unsafe-eval" not in policy
        assert headers["x-content-type-options"] == "nosniff" and headers["x-frame-options"] == "DENY"
        assert "cross-origin-opener-policy" not in headers       # The consent window reports back to the assistant.
    # A page with a stricter rule keeps it.
    assert (await web.get("/login")).headers["content-security-policy"].startswith("default-src 'none'")
    refused = await web.get("/health", headers={"host": "elsewhere.example"})
    assert refused.status_code == 421 and refused.headers["x-frame-options"] == "DENY"
    await browser.aclose()


@pytest.mark.parametrize("address, allowed", [
    ("https://claude.ai/api/mcp/auth_callback", True), ("https://claude.com/api/mcp/auth_callback", True),
    ("https://chatgpt.com/connector/oauth/abc", True), ("http://localhost:4321/callback", True), ("http://127.0.0.1:9/callback", True),
    ("https://elsewhere.example/callback", False), ("https://claude.ai.elsewhere.example/callback", False),
    ("https://claude.ai:8443/callback", False), ("http://claude.ai/callback", False),
])
async def test_an_approval_only_goes_back_to_an_allowed_assistant(hosted, address, allowed):  # noqa: F811
    web = hosted[0]
    reply = await web.post("/register", json={
        "client_name": "Claude", "redirect_uris": [address], "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
    })
    assert reply.status_code == (201 if allowed else 400), reply.text
    if not allowed:
        assert reply.json()["error"] == "invalid_redirect_uri"


async def test_a_flood_of_registrations_neither_fills_the_disk_nor_shuts_residents_out(gateway, monkeypatch):  # noqa: F811
    web, store = gateway
    monkeypatch.setattr(access, "MAX_UNUSED_CLIENTS", 3)
    monkeypatch.setattr(access, "MAX_PENDING", 2)
    first = await register(web, name="Used")
    request_id = await start_authorization(web, first["client_id"], pkce()[1])
    approved = await web.post("/consent", data={
        "request": request_id, "action": "register", "invite": store.create_invite(), "new_handle": "reader",
        "new_passphrase": PASSPHRASE, "new_passphrase_again": PASSPHRASE,
    })
    assert approved.status_code == 302
    resident = await register(web, name="Waiting for an approval")
    await start_authorization(web, resident["client_id"], pkce()[1])
    for number in range(8):
        latest = await register(web, name=f"Flood {number}")
    assert store.client_names() == ["Used", "Waiting for an approval", "Flood 5", "Flood 6", "Flood 7"]
    waiting = [await start_authorization(web, latest["client_id"], pkce()[1]) for _ in range(4)]
    assert [store.get_pending(item) is not None for item in waiting] == [False, False, True, True]


def test_an_assistant_registered_before_this_rule_counts_as_used(tmp_path):
    import sqlite3

    path = tmp_path / "access.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE oauth_clients (client_id TEXT PRIMARY KEY, info TEXT NOT NULL, created_at TEXT NOT NULL)")
        db.execute("INSERT INTO oauth_clients VALUES ('old', '{}', '2026-01-01')")
    store = AccessStore(path)
    with store._lock:
        assert store._conn.execute("SELECT used FROM oauth_clients").fetchone()[0] == 1
    store.close()


async def test_wrong_attempts_are_counted_by_address_and_the_address_is_never_written_down(gateway, monkeypatch):  # noqa: F811
    web, store = gateway
    monkeypatch.setattr(access, "ADDRESS_ATTEMPTS", 3)
    await (await sign_up(web, store, "reader")).aclose()
    app = web._transport.app

    def at(address):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(address, 5000)), base_url=MCP_ORIGIN)

    def attempt(client, handle, secret=PASSPHRASE, **more):
        return client.post("/login", data={"handle": handle, "passphrase": secret, **more}, headers=ORIGIN)

    async with at("203.0.113.9") as stranger, at("198.51.100.7") as elsewhere:
        for guess in ("someone", "another"):
            assert (await attempt(stranger, guess)).status_code == 200
        # A typing mistake is no guess at a secret. A hospital full of them locks nobody out.
        for typed in ({"new_handle": "a b"}, {"new_handle": "newcomer", "new_passphrase": "one", "new_passphrase_again": "two"}):
            assert (await attempt(stranger, "", action="register", invite="wrong", **typed)).status_code == 200
        assert (await attempt(stranger, "", action="register", invite="wrong", new_handle="newcomer")).status_code == 200
        locked = await attempt(stranger, "reader")
        assert locked.status_code == 429 and COOKIE not in stranger.cookies
        assert (await attempt(elsewhere, "reader")).status_code == 303
        request_id = await start_authorization(web, (await register(web))["client_id"], pkce()[1])
        consent = await stranger.post("/consent", data={"request": request_id, "handle": "reader", "passphrase": PASSPHRASE})
        assert consent.status_code == 429
    # A new passphrase code does not say whose it is, so trying handles with a found one is guessing as well.
    form = {"action": "register", "invite": store.create_invite(handle="reader"), "new_passphrase": PASSPHRASE,
            "new_passphrase_again": PASSPHRASE}
    async with at("203.0.113.10") as finder:
        tried = [await attempt(finder, "", new_handle=handle, **form) for handle in ("someone", "another", "third", "reader")]
        assert [reply.status_code for reply in tried] == [200, 200, 200, 429]
    assert all(b"203.0.113" not in file.read_bytes() for file in store.path.parent.iterdir())


def test_addresses_are_grouped_by_network_and_forgotten_when_there_are_too_many(tmp_path, monkeypatch):
    # Every address one line can use is one network, or it could lock a handle everywhere on its own.
    assert access._network("2001:db8:1:2:aaaa::1") == access._network("2001:db8:1:ff03::1") != access._network("2001:db8:2:2::1")
    assert access._network("203.0.113.9") == access._network("::ffff:203.0.113.9") == "203.0.113.9" and access._network("") == ""
    monkeypatch.setattr(access, "MAX_ADDRESSES", 2)
    store = AccessStore(tmp_path / "access.sqlite3")
    for address in ("10.0.0.1", "10.0.0.2", "10.0.0.1", "10.0.0.3"):
        store.record_address_failure(address)
    assert list(store._failures) == ["10.0.0.1", "10.0.0.3"]
    store.close()


async def test_the_wait_does_not_tell_a_stranger_which_handles_exist(gateway, monkeypatch):  # noqa: F811
    web, store = gateway
    await (await sign_up(web, store, "reader")).aclose()
    hashed, derive = [], passphrase._derive
    monkeypatch.setattr(passphrase, "_derive", lambda *args: hashed.append(args[2:]) or derive(*args))
    for handle in ("reader", "nobody-here"):
        reply = await web.post("/login", data={"handle": handle, "passphrase": "not the passphrase"}, headers=ORIGIN)
        assert "do not match" in reply.text
    assert len(hashed) == 4 and len(set(hashed)) == 1  # The digest that tries are counted under, and the passphrase.
    # What could not possibly succeed costs a stranger's request nothing more.
    for form in ({"handle": "x" * 5000, "passphrase": "p"},
                 {"action": "register", "invite": "0000-0000-0000-0000", "new_handle": "newcomer",
                  "new_passphrase": PASSPHRASE, "new_passphrase_again": PASSPHRASE}):
        assert (await web.post("/login", data=form, headers=ORIGIN)).status_code == 200
    assert len(hashed) == 4 and max(map(len, store._failures)) < 100


async def test_someone_who_lost_their_passphrase_chooses_the_new_one_themselves(gateway):  # noqa: F811
    web, store = gateway
    reader, visitor = await sign_up(web, store, "reader"), await sign_up(web, store, "visitor")
    replaced, code = store.create_invite(handle="reader"), store.create_invite(handle=" Reader ")
    fresh = httpx.AsyncClient(transport=web._transport, base_url=MCP_ORIGIN)

    def choose(code, handle, secret="another long passphrase"):
        return fresh.post("/login", headers=ORIGIN, data={
            "action": "register", "invite": code, "new_handle": handle, "new_passphrase": secret, "new_passphrase_again": secret})

    assert "not valid" in (await choose(replaced, "reader")).text          # Only the newest code counts.
    for handle in ("visitor", "newcomer"):                                # It opens nobody else's account, and no new one.
        assert "the handle you already have" in (await choose(code, handle)).text
    for _ in range(access.LOCKOUT_ATTEMPTS):
        store.authenticate(handle="reader", passphrase="a wrong passphrase")
    assert (await choose(code, "reader")).status_code == 303
    assert (await fresh.get("/api/flags")).status_code == 200
    assert (await reader.get("/api/flags")).status_code == 401 and (await visitor.get("/api/flags")).status_code == 200
    assert store.authenticate(handle="reader", passphrase=PASSPHRASE) is None
    assert store.authenticate(handle="reader", passphrase="another long passphrase") is not None
    assert "not valid" in (await choose(code, "reader")).text and len(store.list_learners()) == 2
    late = store.create_invite(handle="reader")
    store.disable_learner("reader")
    assert "the handle you already have" in (await choose(late, "reader")).text
    for handle in ("reader", "nobody"):
        with pytest.raises(access.InviteError):
            store.create_invite(handle=handle)
    for client in (reader, visitor, fresh):
        await client.aclose()


async def test_signing_out_everywhere_ends_only_ones_own_sessions(gateway):  # noqa: F811
    web, store = gateway
    one, other = await sign_up(web, store, "reader"), await sign_up(web, store, "visitor")
    second = httpx.AsyncClient(transport=web._transport, base_url=MCP_ORIGIN)
    await second.post("/login", data={"handle": "reader", "passphrase": PASSPHRASE}, headers=ORIGIN)
    assert (await second.get("/api/flags")).status_code == 200
    assert (await one.delete("/api/browsers", headers=ORIGIN)).status_code == 204
    assert (await second.get("/api/flags")).status_code == 401
    assert (await other.get("/api/flags")).status_code == 200
    for client in (one, other, second):
        await client.aclose()


async def test_the_health_address_knows_when_the_records_cannot_be_reached(hosted, gateway, monkeypatch):  # noqa: F811
    from vademecum_mcp import server
    from vademecum_mcp.api_client import ApiClient, ApiError

    web, asked, down = hosted[0], [], False
    get = ApiClient.get

    async def answer(self, path, **more):
        asked.append(path)
        if down == "silent":
            await anyio.sleep_forever()
        if down:
            raise ApiError("unreachable", "x", 503)
        return await get(self, path, **more)

    monkeypatch.setattr(ApiClient, "get", answer)
    for _ in range(3):
        assert (await web.get("/health")).json() == {"status": "ok"}
    assert len(asked) <= 1                                       # However often a stranger asks.
    monkeypatch.setattr(server, "HEALTH_SECONDS", 0)
    for down in (True, "silent"):
        monkeypatch.setattr(server, "HEALTH_PATIENCE", 0.05)
        with anyio.fail_after(10):                               # A service that says nothing must not keep the caller waiting.
            reply = await web.get("/health")
        assert reply.status_code == 503 and reply.json() == {"status": "unavailable"}
        assert (await gateway[0].get("/health")).status_code == 200   # A personal copy speaks for itself only.
        down = False
        monkeypatch.setattr(server, "HEALTH_PATIENCE", 10)       # A busy computer is no silent service.
        assert (await web.get("/health")).status_code == 200
