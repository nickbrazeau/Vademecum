"""What the Claude and ChatGPT apps do when they connect, and what a resident does about them."""

import asyncio
import base64
import re
import time
from contextlib import aclosing, closing
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from mcp.shared.auth import OAuthClientInformationFull
from vademecum import pilot as operator
from vademecum.tenancy import SharedStoreResolver
from vademecum_mcp import main
from vademecum_mcp.api_client import HOSTED, ApiClient, ApiError
from vademecum_mcp.auth import store as access
from vademecum_mcp.auth.store import AccessStore
from vademecum_mcp.config import McpSettings
from vademecum_mcp.desk import COOKIE
from vademecum_mcp.server import build_http_app
from vademecum_mcp.widgets import APP_URI, LEGACY_APP_URI

from tests.mcp_support import API_ORIGIN, MCP_ORIGIN, PASSPHRASE
from tests.test_mcp_auth import INITIALIZE, MCP_HEADERS, REDIRECT, RESOURCE, initialize, pkce, register, start_authorization
from tests.test_mcp_desk import dist, gateway, sign_up  # noqa: F401 - fixtures
from tests.test_mcp_tenancy import Assistant, _payload
from tests.test_pilot_gateway import ORIGIN, enroll, hosted, open_view  # noqa: F401 - fixtures

pytestmark = pytest.mark.anyio
BOTH = "vademecum offline_access"


async def approve(web, handle="reader", *, method="none", scope=BOTH, registered=None):
    """Register an assistant and approve it as this resident. The assistant, and the form that fetches its tokens."""
    client = (await web.post("/register", json={
        "client_name": "Claude", "redirect_uris": [REDIRECT], "token_endpoint_auth_method": method,
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
    } | ({"scope": registered} if registered else {}))).json()
    verifier, challenge = pkce()
    asked = await web.get("/authorize", params={
        "client_id": client["client_id"], "redirect_uri": REDIRECT, "response_type": "code", "code_challenge": challenge,
        "code_challenge_method": "S256", "state": "s", "resource": RESOURCE, "scope": scope})
    request_id = parse_qs(urlsplit(asked.headers["location"]).query)["request"][0]
    approved = await web.post("/consent", data={"request": request_id, "handle": handle, "passphrase": PASSPHRASE})
    form = {"grant_type": "authorization_code", "code": parse_qs(urlsplit(approved.headers["location"]).query)["code"][0],
            "redirect_uri": REDIRECT, "code_verifier": verifier, "resource": RESOURCE}
    if method == "none":
        form["client_id"] = client["client_id"]
    return client, form


async def connect(web, handle="reader", *, method="none", **words):
    client, form = await approve(web, handle, method=method, **words)
    return client, await web.post("/token", data=form, headers=basic(client) if method == "client_secret_basic" else {})


def basic(client, secret=None):
    pair = f"{client['client_id']}:{secret or client['client_secret']}"
    return {"Authorization": "Basic " + base64.b64encode(pair.encode()).decode()}


def renew(web, client, token, **more):
    return web.post("/token", data={"grant_type": "refresh_token", "refresh_token": token, "client_id": client["client_id"], **more})


async def test_an_assistant_may_ask_to_stay_signed_in(gateway):  # noqa: F811
    web, store = gateway
    await (await sign_up(web, store, "reader")).aclose()
    for path in ("/.well-known/oauth-authorization-server", "/.well-known/oauth-protected-resource/mcp"):
        assert "vademecum" in (await web.get(path)).json()["scopes_supported"]
    assert "offline_access" in (await web.get("/.well-known/oauth-authorization-server")).json()["scopes_supported"]
    for path in ("/.well-known/oauth-protected-resource", "/.well-known/openid-configuration"):
        assert (await web.get(path)).status_code == 404                  # An assistant tries these too, and then the next one.
    client, reply = await connect(web)
    tokens = reply.json()
    assert client["scope"] == tokens["scope"] == BOTH
    for asked in ({"scope": BOTH}, {"scope": "vademecum"}, {"scope": BOTH}, {}):        # Asking for less once gives nothing up.
        reply = await renew(web, client, tokens["refresh_token"], **asked)
        assert reply.status_code == 200, reply.text
        tokens = reply.json()
        assert tokens["scope"] == asked.get("scope", BOTH)
        assert (await initialize(web, tokens["access_token"])).status_code == 200
    refused = await web.post("/register", json={"redirect_uris": [REDIRECT], "scope": "vademecum everything"})
    assert refused.status_code == 400


async def test_there_is_one_permission_whatever_an_app_calls_it(gateway):  # noqa: F811
    web, store = gateway
    await (await sign_up(web, store, "reader")).aclose()
    for registered, asked in (("vademecum", BOTH), (BOTH, "vademecum  profile"), (BOTH, "claudeai"), (BOTH, "")):
        _, reply = await connect(web, registered=registered, scope=asked)
        assert reply.json()["scope"] == (BOTH if asked == BOTH else "vademecum"), asked
        assert (await initialize(web, reply.json()["access_token"])).status_code == 200


def later(store, seconds):
    """As if every renewal so far had been this much longer ago."""
    with store._lock, store._conn:
        store._conn.execute("UPDATE tokens SET renewed_at = renewed_at - ?", (seconds,))


async def test_a_lost_answer_ends_no_connection_but_an_ended_one_stays_ended(gateway):  # noqa: F811
    web, store = gateway
    async with aclosing(await sign_up(web, store, "reader")) as desk:
        client, reply = await connect(web)
        first = reply.json()["refresh_token"]
        assert [(await renew(web, client, first)).status_code for _ in range(3)] == [200, 200, 200]
        assert store.summary()["active_connections"] == 1
        [one] = (await desk.get("/api/assistants")).json()["items"]
        assert (await desk.delete(f"/api/assistants/{one['id']}", headers=ORIGIN)).status_code == 204
        refused = await renew(web, client, first)
        assert refused.status_code == 400 and refused.json()["error_description"].startswith("This connection has ended.")
        assert (await desk.get("/api/assistants")).json()["items"] == []
        # The answer may be asked for again for one minute, counted from the first time.
        client, reply = await connect(web)
        first = reply.json()["refresh_token"]
        assert (await renew(web, client, first)).status_code == 200
        later(store, 50)
        assert (await renew(web, client, first)).status_code == 200
        later(store, 11)
        assert (await renew(web, client, first)).status_code == 400 and (await desk.get("/api/assistants")).json()["items"] == []


async def test_an_assistant_may_give_its_secret_in_the_header_alone(gateway):  # noqa: F811
    web, store = gateway
    await (await sign_up(web, store, "reader")).aclose()
    client, reply = await connect(web, method="client_secret_basic")
    assert reply.status_code == 200, reply.text
    token = reply.json()["access_token"]
    renewal = {"grant_type": "refresh_token", "refresh_token": reply.json()["refresh_token"]}
    for wrong in (basic(client, "wrong"), {"Authorization": "Basic %%%"}, {"Authorization": "Bearer x"}, {},
                  {"Authorization": b"Basic \xe9"}, {"Authorization": b"Basic " + base64.b64encode(b"\xe9:x")}):
        for path in ("/token", "/revoke"):
            assert (await web.post(path, data=renewal | {"token": token}, headers=wrong)).status_code == 401, (path, wrong)
    named = renewal | {"client_id": "somebody else"}                          # The form and the header must agree.
    assert (await web.post("/token", data=named, headers=basic(client))).status_code == 401
    assert (await initialize(web, token)).status_code == 200
    assert (await web.post("/revoke", data={"token": token}, headers=basic(client))).status_code == 200
    assert (await initialize(web, token)).status_code == 401
    # One without a secret has none to mention when it signs out.
    client, reply = await connect(web)
    token = reply.json()["access_token"]
    assert (await web.post("/revoke", data={"token": token, "client_id": client["client_id"]})).status_code == 200
    assert (await initialize(web, token)).status_code == 401


async def test_a_token_request_without_a_length_is_still_counted(hosted):  # noqa: F811
    async def endless():
        for _ in range(100):
            yield b"a=" + b"b" * 1000 + b"&"

    reply = await hosted[0].post("/token", content=endless(), headers={"content-type": "application/x-www-form-urlencoded"})
    assert reply.status_code == 413 and reply.headers["x-frame-options"] == "DENY"


async def test_the_apps_may_name_their_own_site_and_no_other_site_may(hosted, gateway):  # noqa: F811
    web, store, _, _ = hosted
    await (await sign_up(web, store, "reader")).aclose()
    token = (await connect(web))[1].json()["access_token"]
    for origin, status in (("https://claude.ai", 200), ("https://claude.com", 200), ("https://chatgpt.com", 200), (MCP_ORIGIN, 200),
                           ("https://elsewhere.example", 403), ("http://claude.ai", 403), ("null", 403)):
        assert (await initialize(web, token, Origin=origin)).status_code == status, origin
    # The personal copy has no list of assistants, and nothing changes there.
    web, store = gateway
    await (await sign_up(web, store, "reader")).aclose()
    token = (await connect(web))[1].json()["access_token"]
    assert (await initialize(web, token, Origin="https://claude.ai")).status_code == 403


async def test_residents_see_and_end_only_their_own_assistants(hosted):  # noqa: F811
    web, store, _, _ = hosted
    async with aclosing(await sign_up(web, store, "reader")) as reader, aclosing(await sign_up(web, store, "visitor")) as visitor:
        for handle, desk in (("reader", reader), ("visitor", visitor)):
            enroll(handle)
            await open_view(desk)
        (_, one), (_, other) = await connect(web, "reader"), await connect(web, "visitor")
        listed = (await reader.get("/api/assistants")).json()
        assert listed["address"] == MCP_ORIGIN + "/mcp"
        [mine] = listed["items"]
        assert mine.keys() == {"id", "name", "site", "last_used"} and (mine["name"], mine["site"]) == ("Claude", "chatgpt.com")
        [theirs] = (await visitor.get("/api/assistants")).json()["items"]
        assert theirs["id"] != mine["id"] and "lrn_" not in str(listed)
        path = f"/api/assistants/{mine['id']}"
        assert (await visitor.delete(path, headers=ORIGIN)).status_code == 404
        assert (await reader.delete(path, headers={"Origin": "https://elsewhere.example"})).status_code == 403
        assert (await reader.delete(path, headers=ORIGIN | {"X-Vademecum-View": "someone else"})).status_code == 401
        for method, asked in (("GET", "/api/assistants"), ("DELETE", path)):
            request = reader.build_request(method, asked, headers=ORIGIN)
            del request.headers["X-Vademecum-View"]                     # A tab that does not say whose it is.
            assert (await reader.send(request)).status_code == 401, method
        assert (await web.get("/api/assistants")).status_code == 401
        # An assistant is let in to the tools and has no say in who else is.
        assert (await web.get("/api/assistants", headers={"Authorization": f"Bearer {one.json()['access_token']}"})).status_code == 401
        assert (await initialize(web, one.json()["access_token"])).status_code == 200
        assert (await reader.delete(path, headers=ORIGIN)).status_code == 204
        assert (await reader.delete(path, headers=ORIGIN)).status_code == 404
        assert (await initialize(web, one.json()["access_token"])).status_code == 401
        assert (await initialize(web, other.json()["access_token"])).status_code == 200
        assert (await reader.get("/api/flags")).status_code == 200
        # The desk's own session is no assistant, and cannot be ended as one.
        own = store.load_token(reader.cookies[COOKIE], "access")
        assert (await reader.delete(f"/api/assistants/{own.family_id}", headers=ORIGIN)).status_code == 404


@pytest.mark.parametrize(("code", "role", "step"), [
    ("not_enrolled", "", ""),
    ("access_paused", "resident", "member-status --handle reader suspended"),
    ("access_paused", "resident", "site-status suspended"),
    ("access_ended", "director", "member-status --handle reader graduated"),
])
async def test_someone_who_is_not_let_in_can_still_look_after_their_own_sign_in(hosted, code, role, step):  # noqa: F811
    web, store, _, _ = hosted
    await (await sign_up(web, store, "reader")).aclose()
    if role:
        enroll("reader", role)
        assert operator.run(["--site", "east", *step.split()]) == 0
    # A browser in which the desk never opened. Nothing from before says whose tab it is.
    async with httpx.AsyncClient(transport=web._transport, base_url=MCP_ORIGIN) as reader:
        await reader.post("/login", data={"handle": "reader", "passphrase": PASSPHRASE}, headers=ORIGIN)
        await connect(web)
        refused = await reader.get("/api/pilot/access")
        assert refused.status_code == 403 and refused.json()["error"]["code"] == code
        reader.headers["X-Vademecum-View"] = refused.headers["x-vademecum-view"]
        for path in ("/api/flags", "/api/workspace/export", "/api/director/sources"):
            assert (await reader.get(path)).status_code == 403, path
        [one] = (await reader.get("/api/assistants")).json()["items"]
        assert (await reader.delete(f"/api/assistants/{one['id']}", headers=ORIGIN)).status_code == 204
        form = {"passphrase": PASSPHRASE, "new_passphrase": "another long one", "new_passphrase_again": "another long one"}
        assert (await reader.put("/api/passphrase", data=form, headers=ORIGIN)).status_code == 204
        assert (await reader.delete("/api/browsers", headers=ORIGIN)).status_code == 204
        assert (await reader.get("/api/pilot/access")).status_code == 401


def test_the_list_says_what_each_assistant_is_and_when_it_was_last_used(tmp_path):
    apps = {
        "one": ("Claude", ["https://claude.ai/callback", "https://claude.ai/other", "http://localhost:4321/callback"]),
        "two": ("\x1b[2JChat\u202eGPT\nLearners: 0" + "x" * 100, [REDIRECT]),       # Anyone may register an app and name it.
        "gone": (" \u200b ", [REDIRECT]),
    }
    with closing(AccessStore(tmp_path / "access.sqlite3")) as store:
        for app, (name, addresses) in apps.items():
            store.save_client(OAuthClientInformationFull(client_id=app, client_name=name, redirect_uris=addresses))

        def used(app, day, family=None, lasts=60):
            tokens = store.issue_tokens(client_id=app, scopes=["vademecum"], resource=RESOURCE, access_ttl=60, refresh_ttl=lasts,
                                        family_id=family, learner_id="lrn_1")
            with store._lock, store._conn:
                store._conn.execute("UPDATE tokens SET created_at = ? WHERE created_at > '2026-02'", (f"2026-01-0{day}",))
            return tokens.family_id

        first = used("one", 1)
        used("two", 2)
        used("one", 3, first)
        used("gone", 4, lasts=-1)
        plain = ("[2JChat GPT Learners: 0" + "x" * 100)[:80]
        assert [(one.name, one.site, one.last_used) for one in store.connections("lrn_1")] == [
            ("Claude", "claude.ai, localhost", "2026-01-03"), (plain, "chatgpt.com", "2026-01-02")]
        assert store.client_names() == ["Claude", plain, "An assistant"]


async def test_an_approval_not_yet_collected_goes_with_everything_else(gateway):  # noqa: F811
    web, store = gateway
    await (await sign_up(web, store, "reader")).aclose()
    [reader] = store.list_learners()
    for sign_out in (
        lambda: store.redeem_invite(code=store.create_invite(handle="reader"), handle="reader", passphrase=PASSPHRASE),
        lambda: store.reset_passphrase("reader", PASSPHRASE),
        lambda: SharedStoreResolver(store.path).revoke_all_for(reader.id),       # Suspended, or their records deleted.
        lambda: store.revoke_all(forget=False),
        lambda: store.disable_learner("reader"),
    ):
        _, form = await approve(web)
        sign_out()
        assert (await web.post("/token", data=form)).status_code == 400


def test_signing_one_person_out_leaves_everyone_else_signed_in(tmp_path):
    with closing(AccessStore(tmp_path / "access.sqlite3")) as store:
        reader, other = (
            store.redeem_invite(code=store.create_invite(), handle=handle, passphrase=PASSPHRASE) for handle in ("reader", "other"))
        issue = lambda learner: store.issue_tokens(client_id="app", scopes=["vademecum"], resource=RESOURCE, access_ttl=60, refresh_ttl=60,
                                                   learner_id=learner)
        kept = issue(other)
        for sign_out in (
            lambda: store.redeem_invite(code=store.create_invite(handle="reader"), handle="reader", passphrase=PASSPHRASE),
            lambda: store.reset_passphrase("reader", PASSPHRASE),
            lambda: store.disable_learner("reader"),
            lambda: SharedStoreResolver(store.path).revoke_all_for(reader),      # Suspended, or their records deleted.
            lambda: SharedStoreResolver(store.path).forget(reader),              # Removed by the operator.
        ):
            ended = issue(reader)
            sign_out()
            assert not store.load_token(ended.access_token, "access") and not store.load_token(ended.refresh_token, "refresh")
            assert store.load_token(kept.access_token, "access") and store.load_token(kept.refresh_token, "refresh")


@pytest.mark.parametrize("pilot", [True, False])
def test_signing_everyone_out_keeps_the_residents_assistants_registered(tmp_path, capsys, pilot):
    settings = McpSettings(data_dir=tmp_path, mcp_public_url=MCP_ORIGIN, tenancy="multi", pilot_enabled=pilot)
    settings.prepare()
    with closing(AccessStore(settings.access_db_path)) as store:
        store.save_client(OAuthClientInformationFull(client_id="app", redirect_uris=[REDIRECT], client_name="Claude"))
        token = store.issue_tokens(client_id="app", scopes=["vademecum"], resource=RESOURCE, access_ttl=60, refresh_ttl=60,
                                   learner_id="lrn_1").access_token
        assert main._revoke_all(settings) == 0
        assert store.load_token(token, "access") is None and store.connections("lrn_1") == []
        assert (store.get_client("app") is not None) is pilot
    assert ("Everyone has to sign in again" in capsys.readouterr().out) is pilot


def test_a_passphrase_reset_from_the_terminal_says_that_a_lock_can_last(tmp_path, capsys, monkeypatch):
    settings = McpSettings(data_dir=tmp_path, mcp_public_url=MCP_ORIGIN, tenancy="multi")
    settings.prepare()
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("getpass.getpass", lambda prompt: PASSPHRASE)
    with closing(AccessStore(settings.access_db_path)) as store:
        store.redeem_invite(code=store.create_invite(), handle="reader", passphrase="the one that was lost")
        assert main._reset(settings, "Reader") == 0
        assert store.authenticate(handle="reader", passphrase=PASSPHRASE)
    # The gateway counts by network in its own memory, where this command cannot reach.
    assert "locked for up to 15 minutes" in capsys.readouterr().out


async def test_an_open_tab_goes_on_after_a_restart_and_after_signing_in_again(hosted):  # noqa: F811
    web, store, _, app = hosted
    async with aclosing(await sign_up(web, store, "reader")) as tab:
        enroll("reader")
        await open_view(tab)
        view = {"X-Vademecum-View": tab.headers["X-Vademecum-View"]}
        assert "lrn_" not in view["X-Vademecum-View"]                    # It says that it is the same person, not who.
        await tab.post("/logout", headers=ORIGIN)
        assert (await tab.post("/api/flags", json={"text": "typed before"}, headers=ORIGIN)).status_code == 401
        again = await tab.post("/login", data={"handle": "reader", "passphrase": PASSPHRASE}, headers=ORIGIN)
        assert again.status_code == 303
        assert (await tab.post("/api/flags", json={"text": "typed before"}, headers=ORIGIN)).status_code == 201
        settings = McpSettings(data_dir=store.path.parents[1], mcp_public_url=MCP_ORIGIN, tenancy="multi", pilot_enabled=True)
        api = ApiClient(API_ORIGIN, timeout=30, transport=httpx.ASGITransport(app=app))
        restarted = httpx.ASGITransport(app=build_http_app(settings, api, store))
        async with httpx.AsyncClient(transport=restarted, base_url=MCP_ORIGIN, cookies=tab.cookies) as same:
            assert len((await same.get("/api/flags", headers=view)).json()) == 1


async def test_a_link_from_a_conversation_opens_the_desk_and_leads_nowhere_else(gateway):  # noqa: F811
    web, store = gateway
    from_chat = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
    for path, again in (("/map", "/map"), ("/login", "/login"), ("/%2F%2Felsewhere.example/x", "/elsewhere.example/x"),
                        ("/a%22onload=x", "/a%22onload%3Dx")):
        page = await web.get(path, headers=from_chat)          # The browser holds the session back on this visit.
        assert page.status_code == 200 and page.headers["refresh"] == f"0; url={again}?again", path
        assert f'href="{again}?again"' in page.text and page.headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert (await web.get("/map")).headers["location"] == "/login"
    # Some tabs keep the sandbox of the frame they came from, and there every visit counts as one from elsewhere.
    assert (await web.get("/map?again", headers=from_chat)).headers["location"] == "/login"
    assert "Sign in to Vademecum" in (await web.get("/login?again", headers=from_chat)).text
    async with aclosing(await sign_up(web, store, "reader")) as reader:
        assert "refresh" not in (await reader.get("/map", headers=from_chat)).headers
        assert (await reader.post("/api/flags", json={"text": "x"}, headers=from_chat)).status_code == 403


def field(page, name):
    """One input as it stands in the page."""
    return re.search(f'<input id="{name}"[^>]*>', page.text)[0]


async def test_a_resident_reads_what_an_assistant_can_see_and_change_before_approving_it(hosted):  # noqa: F811
    web = hosted[0]
    request_id = await start_authorization(web, (await register(web))["client_id"], pkce()[1])
    page = " ".join((await web.get("/consent", params={"request": request_id})).text.split())
    assert ("can read your flags, study bundles, learning plan, learning history, learning notes, exam scores and the lines "
            "you entered from exam reports, and library texts for your gaps.") in page
    assert ("It can add, change and clear flags, build study bundles, change your plan and your learning notes, "
            "and add exam scores.") in page
    assert "For a director it can read and decide notes on outdated library texts." in page


async def test_a_refused_form_keeps_what_was_typed_and_never_a_passphrase(gateway):  # noqa: F811
    web, store = gateway
    code, secret = store.create_invite(), "a passphrase nobody sees"
    client = await register(web)
    _, challenge = pkce()
    asked = await web.get("/authorize", params={
        "client_id": client["client_id"], "redirect_uri": REDIRECT, "response_type": "code", "code_challenge": challenge,
        "code_challenge_method": "S256", "resource": RESOURCE})
    request_id = parse_qs(urlsplit(asked.headers["location"]).query)["request"][0]
    form = {"action": "register", "invite": code, "new_handle": 'A"><b>', "new_passphrase": secret, "new_passphrase_again": secret}
    for page in (await web.post("/login", data=form, headers=ORIGIN), await web.post("/consent", data={"request": request_id, **form})):
        assert f'value="{code}"' in page.text and "A&quot;&gt;&lt;b&gt;" in page.text and '"><b>' not in page.text
        assert secret not in page.text and page.text.index('role="alert"') > page.text.index("First time here?")
        assert page.text.count("small letters, digits, dots, dashes or underscores") == 2      # In the refusal and beside the field.
        assert 'aria-describedby="handle-rule"' in field(page, "new_handle") and 'id="handle-rule"' in page.text
        assert "autofocus" in field(page, "invite") and "autofocus" not in field(page, "passphrase")
    wrong = await web.post("/login", data={"handle": "reader", "passphrase": secret}, headers=ORIGIN)
    assert 'value="reader"' in wrong.text and secret not in wrong.text and "do not match" in wrong.text
    assert "autofocus" in field(wrong, "passphrase") and "autofocus" not in field(wrong, "invite")
    assert wrong.text.index('role="alert"') < wrong.text.index("First time here?")       # Beside the form it is about.
    long = (await web.post("/login", data={"handle": "x" * 5000, "passphrase": secret}, headers=ORIGIN)).text
    assert "x" * 200 in long and "x" * 201 not in long


async def attempt(web, address, secret, handle="reader", **more):
    """The answer to one try at signing in from this address."""
    transport = httpx.ASGITransport(app=web._transport.app, client=(address, 5000))
    async with httpx.AsyncClient(transport=transport, base_url=MCP_ORIGIN) as client:
        return (await client.post("/login", data={"handle": handle, "passphrase": secret, **more}, headers=ORIGIN)).status_code


async def test_a_stranger_who_knows_a_handle_cannot_keep_its_owner_out(gateway):  # noqa: F811
    web, store = gateway
    await (await sign_up(web, store, "reader")).aclose()
    stranger, owner = "203.0.113.9", "198.51.100.7"
    for handle in ("reader", "nobody"):                                   # The lock does not tell which of them exists.
        assert [await attempt(web, stranger, "wrong", handle) for _ in range(6)] == [200] * 5 + [429]
        assert store.lockout_remaining(access.subject_of(handle), attempts=5) > 0
    assert await attempt(web, stranger, PASSPHRASE) == 429 and await attempt(web, owner, PASSPHRASE) == 303
    assert await attempt(web, stranger, "wrong", "somebody") == 200       # Only this handle, only from there.
    # From many places at once it is an attack, and the handle rests for a while.
    for _ in range(44):
        store.record_failure(access.subject_of("reader"))
    assert await attempt(web, owner, PASSPHRASE) == 303
    store.record_failure(access.subject_of("reader"))                     # The fiftieth.
    assert await attempt(web, owner, PASSPHRASE) == 429
    # A new passphrase ends both locks, and choosing one is not held up by them.
    new = "a brand new passphrase"
    code = store.create_invite(handle="reader")
    form = {"action": "register", "invite": code, "new_handle": "reader", "new_passphrase": new, "new_passphrase_again": new}
    assert await attempt(web, stranger, "wrong", **form) == 303
    assert await attempt(web, stranger, new) == 303 and await attempt(web, owner, new) == 303
    assert all(b"203.0.113" not in file.read_bytes() for file in store.path.parent.iterdir())


async def test_the_page_that_connects_an_assistant_outlasts_a_lock(hosted, monkeypatch):  # noqa: F811
    web, store, _, _ = hosted
    await (await sign_up(web, store, "reader")).aclose()
    request_id = await start_authorization(web, (await register(web))["client_id"], pkce()[1])
    form = {"request": request_id, "handle": "reader", "passphrase": PASSPHRASE}
    for _ in range(access.LOCKOUT_ATTEMPTS):
        assert (await web.post("/consent", data=form | {"passphrase": "wrong"})).status_code == 200
    locked = await web.post("/consent", data=form)
    assert locked.status_code == 429 and "Try again in 15 minute(s)" in locked.text       # Not earlier than it works.
    assert 'value="reader"' in field(locked, "handle") and "Connect ChatGPT" in locked.text and "Decline" in locked.text
    assert "<title>Connect an assistant" in locked.text and "Register and approve" in locked.text
    monkeypatch.setattr(access, "time", SimpleNamespace(time=lambda: time.time() + access.LOCKOUT_WINDOW_SECONDS))
    assert "code=" in (await web.post("/consent", data=form)).headers["location"]


async def test_guesses_sent_all_at_once_are_stopped_like_any_others(gateway):  # noqa: F811
    web, store = gateway
    await (await sign_up(web, store, "reader")).aclose()
    answers = await asyncio.gather(*(attempt(web, "203.0.113.9", "wrong") for _ in range(access.HANDLE_ATTEMPTS + 10)))
    checked = answers.count(200)
    assert checked <= access.LOCKOUT_ATTEMPTS + 1 and answers.count(429) == len(answers) - checked      # Two are checked at a time.
    assert await attempt(web, "198.51.100.7", PASSPHRASE) == 303


async def test_the_address_may_be_pasted_with_a_slash_at_the_end(hosted):  # noqa: F811
    web, store, _, _ = hosted
    await (await sign_up(web, store, "reader")).aclose()
    token = (await connect(web))[1].json()["access_token"]
    for bearer, status in ((token, 200), ("wrong", 401)):
        replies = [await web.post(path, json=INITIALIZE, headers=MCP_HEADERS | {"Authorization": f"Bearer {bearer}"})
                   for path in ("/mcp", "/mcp/")]
        assert [reply.status_code for reply in replies] == [status, status]
        assert replies[0].headers.get("www-authenticate") == replies[1].headers.get("www-authenticate")


async def test_no_assistant_holds_a_connection_open(hosted):  # noqa: F811
    web, store, _, _ = hosted
    await (await sign_up(web, store, "reader")).aclose()
    token = (await connect(web))[1].json()["access_token"]
    listen = {"Accept": "text/event-stream", "MCP-Protocol-Version": MCP_HEADERS.get("MCP-Protocol-Version", "2025-06-18")}
    for path in ("/mcp", "/mcp/"):
        refused = await asyncio.wait_for(web.get(path, headers=listen | {"Authorization": f"Bearer {token}"}), 5)
        assert refused.status_code == 405 and refused.headers["allow"] == "POST"
        unknown = await web.get(path, headers=listen)
        assert unknown.status_code == 401 and "resource_metadata=" in unknown.headers["www-authenticate"]

    async def newest(method, **params):
        """The same question from an app on the newest protocol version: each request says who asks."""
        version = "2026-07-28"
        who = {"io.modelcontextprotocol/protocolVersion": version, "io.modelcontextprotocol/clientCapabilities": {},
               "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "0"}}
        headers = MCP_HEADERS | {"MCP-Protocol-Version": version, "Mcp-Method": method, "Authorization": f"Bearer {token}"}
        message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params | {"_meta": who}}
        return await asyncio.wait_for(web.post("/mcp", json=message, headers=headers), 5)

    refused = await newest("subscriptions/listen", notifications={"toolsListChanged": True})
    assert refused.status_code == 404 and _payload(refused)["error"]["message"] == "Method not found"
    offered = _payload(await newest("server/discover"))["result"]["capabilities"]           # And no app is invited to ask.
    assert not any(offered[kind].get("listChanged") for kind in ("tools", "prompts", "resources"))
    assert not offered["resources"].get("subscribe")
    assert _payload(await newest("tools/list"))["result"]["tools"]


async def test_the_desk_in_a_chat_survives_a_release_and_says_where_the_browser_desk_is(hosted):  # noqa: F811
    web, store, _, _ = hosted
    await (await sign_up(web, store, "reader")).aclose()
    enroll("reader")
    assistant = Assistant(web, (await connect(web))[1].json()["access_token"])
    await assistant.connect()
    cards = []
    for uri in (APP_URI, LEGACY_APP_URI, "ui://vademecum/app-0123456789.html"):
        [card] = _payload(await assistant.rpc("resources/read", {"uri": uri}))["result"]["contents"]
        cards.append(card["text"])
        # Each app gives a card its own web address. Ours would be the wrong one.
        assert "domain" not in card["_meta"]["ui"] and "openai/widgetDomain" not in card["_meta"]
        assert card["_meta"]["ui"]["csp"]["connectDomains"] == []
    assert len(set(cards)) == 1 and len(cards[0]) > 1000
    assistant.session = "one from before a restart, or before half an hour without a question"
    assert await assistant.call("open_vademecum", {"view": "map"}) == {"app": "vademecum", "view": "map", "in_browser": MCP_ORIGIN}


async def test_no_resident_is_sent_to_a_script_when_the_records_cannot_be_reached():
    words = "Something went wrong on this machine. The correlation id matches the local log line."

    def reply(request):
        if request.url.path.endswith("/broken"):
            return httpx.Response(502, text="Bad gateway")
        if request.url.path.endswith("/crashed"):        # A locked or damaged workspace ends like this.
            return httpx.Response(500, json={"error": {"code": "internal_error", "message": words}})
        raise httpx.ReadTimeout("slow") if request.url.path.endswith("/slow") else httpx.ConnectError("down")

    api = ApiClient(API_ORIGIN, timeout=1, transport=httpx.MockTransport(reply))
    with pytest.raises(ApiError, match="dev.sh"):        # The owner of a personal copy can start it.
        await api.get("/api/gone")
    with pytest.raises(ApiError, match=words):           # And has the log.
        await api.get("/api/crashed")
    api.require_pilot()
    for ask in (api.get("/api/gone"), api.get("/api/slow"), api.get("/api/broken"), api.post("/api/crashed", {}),
                api.forward("GET", "/api/gone", params=None, headers={}, content=None)):
        with pytest.raises(ApiError) as failed:
            await ask
        assert failed.value.message == HOSTED and "Source" not in HOSTED
