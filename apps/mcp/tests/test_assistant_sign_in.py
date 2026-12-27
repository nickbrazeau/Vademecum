"""What the Claude and ChatGPT apps do when they connect, and what a resident does about them."""

import base64
from contextlib import aclosing, closing
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from vademecum_mcp import main
from vademecum_mcp.api_client import HOSTED, ApiClient, ApiError
from vademecum_mcp.auth import store as access
from vademecum_mcp.auth.store import AccessStore
from vademecum_mcp.config import McpSettings
from vademecum_mcp.desk import COOKIE
from vademecum_mcp.server import build_http_app
from vademecum_mcp.widgets import APP_URI, LEGACY_APP_URI

from tests.mcp_support import API_ORIGIN, MCP_ORIGIN, PASSPHRASE
from tests.test_mcp_auth import INITIALIZE, MCP_HEADERS, REDIRECT, RESOURCE, initialize, pkce, register
from tests.test_mcp_desk import dist, gateway, sign_up  # noqa: F401 - fixtures
from tests.test_mcp_tenancy import Assistant, _payload
from tests.test_pilot_gateway import ORIGIN, enroll, hosted, open_view  # noqa: F401 - fixtures

pytestmark = pytest.mark.anyio
BOTH = "vademecum offline_access"


async def connect(web, handle="reader", *, method="none", scope=BOTH, **header):
    """Register an assistant, approve it as this resident and fetch its tokens."""
    client = (await web.post("/register", json={
        "client_name": "Claude", "redirect_uris": [REDIRECT], "token_endpoint_auth_method": method,
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
    })).json()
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
    headers = basic(client) if method == "client_secret_basic" else {}
    reply = await web.post("/token", data=form, headers=headers | header)
    return client, reply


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
    client, reply = await connect(web)
    tokens = reply.json()
    assert client["scope"] == tokens["scope"] == BOTH
    for asked in ({"scope": BOTH}, {"scope": "vademecum"}, {}):
        reply = await renew(web, client, tokens["refresh_token"], **asked)
        assert reply.status_code == 200, reply.text
        tokens = reply.json()
        assert (await initialize(web, tokens["access_token"])).status_code == 200
    refused = await web.post("/register", json={"redirect_uris": [REDIRECT], "scope": "vademecum everything"})
    assert refused.status_code == 400


async def test_a_lost_answer_ends_no_connection_but_an_ended_one_stays_ended(gateway):  # noqa: F811
    web, store = gateway
    async with aclosing(await sign_up(web, store, "reader")) as desk:
        client, reply = await connect(web)
        first = reply.json()["refresh_token"]
        assert [(await renew(web, client, first)).status_code for _ in range(3)] == [200, 200, 200]
        [one] = (await desk.get("/api/assistants")).json()["items"]
        assert (await desk.delete(f"/api/assistants/{one['id']}", headers=ORIGIN)).status_code == 204
        assert (await renew(web, client, first)).status_code == 400
        assert (await desk.get("/api/assistants")).json()["items"] == []


async def test_an_assistant_may_give_its_secret_in_the_header_alone(gateway):  # noqa: F811
    web, store = gateway
    await (await sign_up(web, store, "reader")).aclose()
    client, reply = await connect(web, method="client_secret_basic")
    assert reply.status_code == 200, reply.text
    token = reply.json()["access_token"]
    renewal = {"grant_type": "refresh_token", "refresh_token": reply.json()["refresh_token"]}
    for wrong in (basic(client, "wrong"), {"Authorization": "Basic %%%"}, {"Authorization": "Bearer x"}, {}):
        assert (await web.post("/token", data=renewal, headers=wrong)).status_code == 401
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
    for origin, status in (("https://claude.ai", 200), ("https://chatgpt.com", 200), (MCP_ORIGIN, 200),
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


@pytest.mark.parametrize("pilot", [True, False])
def test_signing_everyone_out_keeps_the_residents_assistants_registered(tmp_path, capsys, pilot):
    from mcp.shared.auth import OAuthClientInformationFull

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


async def test_an_open_tab_goes_on_after_a_restart_and_after_signing_in_again(hosted):  # noqa: F811
    web, store, _, app = hosted
    async with aclosing(await sign_up(web, store, "reader")) as tab:
        enroll("reader")
        await open_view(tab)
        view = {"X-Vademecum-View": tab.headers["X-Vademecum-View"]}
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
        assert page.status_code == 200 and page.headers["refresh"] == f"0; url={again}", path
        assert f'href="{again}"' in page.text and page.headers["cache-control"] == "no-store"
    assert (await web.get("/map")).headers["location"] == "/login"
    async with aclosing(await sign_up(web, store, "reader")) as reader:
        assert "refresh" not in (await reader.get("/map", headers=from_chat)).headers
        assert (await reader.post("/api/flags", json={"text": "x"}, headers=from_chat)).status_code == 403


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
        assert secret not in page.text and "Choose a handle" in page.text
    wrong = await web.post("/login", data={"handle": "reader", "passphrase": secret}, headers=ORIGIN)
    assert 'value="reader"' in wrong.text and secret not in wrong.text and "do not match" in wrong.text


async def test_a_stranger_who_knows_a_handle_cannot_keep_its_owner_out(gateway, monkeypatch):  # noqa: F811
    web, store = gateway
    await (await sign_up(web, store, "reader")).aclose()

    async def attempt(address, secret, handle="reader"):
        transport = httpx.ASGITransport(app=web._transport.app, client=(address, 5000))
        async with httpx.AsyncClient(transport=transport, base_url=MCP_ORIGIN) as client:
            return (await client.post("/login", data={"handle": handle, "passphrase": secret}, headers=ORIGIN)).status_code

    stranger, owner = "203.0.113.9", "198.51.100.7"
    assert [await attempt(stranger, "wrong") for _ in range(access.LOCKOUT_ATTEMPTS + 1)] == [200] * access.LOCKOUT_ATTEMPTS + [429]
    assert await attempt(stranger, PASSPHRASE) == 429 and await attempt(owner, PASSPHRASE) == 303
    assert await attempt(stranger, "wrong", "somebody") == 200            # Only this handle, only from there.
    # From many places at once it is an attack, and the handle rests for a while.
    monkeypatch.setattr("vademecum_mcp.auth.consent.HANDLE_ATTEMPTS", 7)
    for address in ("203.0.113.10", "203.0.113.11"):
        assert await attempt(address, "wrong") == 200
    assert await attempt(owner, PASSPHRASE) == 429
    store.reset_passphrase("reader", "a brand new passphrase")
    assert await attempt(stranger, "a brand new passphrase") == 303
    assert all(b"203.0.113" not in file.read_bytes() for file in store.path.parent.iterdir())


async def test_the_address_may_be_pasted_with_a_slash_at_the_end(hosted):  # noqa: F811
    web, store, _, _ = hosted
    await (await sign_up(web, store, "reader")).aclose()
    token = (await connect(web))[1].json()["access_token"]
    for bearer, status in ((token, 200), ("wrong", 401)):
        replies = [await web.post(path, json=INITIALIZE, headers=MCP_HEADERS | {"Authorization": f"Bearer {bearer}"})
                   for path in ("/mcp", "/mcp/")]
        assert [reply.status_code for reply in replies] == [status, status]
        assert replies[0].headers.get("www-authenticate") == replies[1].headers.get("www-authenticate")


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
        assert "domain" not in card["_meta"]["ui"] and card["_meta"]["ui"]["csp"]["connectDomains"] == []
    assert len(set(cards)) == 1 and len(cards[0]) > 1000
    assert await assistant.call("open_vademecum", {"view": "map"}) == {"app": "vademecum", "view": "map", "in_browser": MCP_ORIGIN}


async def test_no_resident_is_sent_to_a_script_when_the_records_cannot_be_reached():
    def reply(request):
        if request.url.path.endswith("/broken"):
            return httpx.Response(502, text="Bad gateway")
        raise httpx.ReadTimeout("slow") if request.url.path.endswith("/slow") else httpx.ConnectError("down")

    api = ApiClient(API_ORIGIN, timeout=1, transport=httpx.MockTransport(reply))
    with pytest.raises(ApiError, match="dev.sh"):        # The owner of a personal copy can start it.
        await api.get("/api/gone")
    api.require_pilot()
    for ask in (api.get("/api/gone"), api.get("/api/slow"), api.get("/api/broken"),
                api.forward("GET", "/api/gone", params=None, headers={}, content=None)):
        with pytest.raises(ApiError) as failed:
            await ask
        assert failed.value.message == HOSTED and "Source" not in HOSTED
