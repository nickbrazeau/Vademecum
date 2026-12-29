"""Exercise actual invitation, OAuth, gateway, operator and resident boundaries."""

import asyncio
import json
import re
import shutil
import sqlite3
from contextlib import aclosing, asynccontextmanager, closing
from datetime import date, timedelta

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from pydantic import BaseModel
from tests.mcp_support import API_ORIGIN, MCP_ORIGIN, PASSPHRASE
from tests.test_mcp_desk import sign_up as register_browser
from tests.test_mcp_tenancy import Assistant, _payload, sign_up as register_assistant

from vademecum import pilot
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.db import connect
from vademecum.storage import curriculum
from vademecum.storage.common import wire
from vademecum.tenancy import SharedStoreResolver
from vademecum_mcp.api_client import TOKEN_HEADER, ApiClient
from vademecum_mcp.auth.store import AccessStore
from vademecum_mcp.config import McpSettings
from vademecum_mcp.desk import COOKIE
from vademecum_mcp.server import Server, build_http_app

pytestmark = pytest.mark.anyio
ORIGIN = {"Origin": MCP_ORIGIN}
END = (date.today() + timedelta(days=10)).isoformat()


@pytest.fixture
async def hosted(tmp_path, monkeypatch):
    async with start_stack(tmp_path / "pilot", monkeypatch) as stack:
        yield stack


async def test_gateway_rejects_a_personal_api_on_the_configured_port(tmp_path):
    settings = McpSettings(data_dir=tmp_path, mcp_public_url=MCP_ORIGIN, tenancy="multi", pilot_enabled=True)
    settings.prepare()
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={
        "status": "ok", "pilot_enabled": False, "tenancy": "single", "model_mode": "host",
    }))
    with closing(AccessStore(settings.access_db_path)) as store:
        gateway = build_http_app(settings, ApiClient(API_ORIGIN, timeout=5, transport=transport), store)
        with pytest.raises(RuntimeError, match="requires the hosted pilot API"):
            async with gateway.router.lifespan_context(gateway):
                pytest.fail("A personal API must not serve a pilot gateway")


@asynccontextmanager
async def start_stack(data, monkeypatch, *, restored=False, questions=False):
    cfg = Settings(data_dir=data, tenancy="multi", model_provider="host", pilot_enabled=True, literature_enabled=False,
                   questions_enabled=questions)
    proxy = McpSettings(data_dir=data, mcp_public_url=MCP_ORIGIN, tenancy="multi", pilot_enabled=True, questions_enabled=questions)
    proxy.prepare()
    monkeypatch.setattr(pilot, "get_settings", lambda: cfg)
    # A stand-in for the built desk, not whatever this machine has built.
    desk = data.parent / "desk"
    desk.mkdir(exist_ok=True)
    (desk / "index.html").write_text("<!doctype html><title>Vademecum desk</title>", encoding="utf-8")
    proxy = proxy.model_copy(update={"mcp_desk_dist": desk})
    if not restored:
        assert pilot.run(["--site", "east", "create-site", "--name", "East"]) == 0
    resolver = SharedStoreResolver(proxy.access_db_path)
    app = create_app(cfg, token_resolver=resolver)
    with closing(AccessStore(proxy.access_db_path)) as store:
        if restored:
            store.revoke_all()
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            gateway = build_http_app(proxy, ApiClient(API_ORIGIN, timeout=30, transport=transport), store)
            async with gateway.router.lifespan_context(gateway):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway), base_url=MCP_ORIGIN) as web:
                    async with httpx.AsyncClient(transport=transport, base_url=API_ORIGIN) as internal:
                        yield web, store, internal, app


def enroll(handle, role="resident"):
    cmd = ["--site", "east", "enroll", "--handle", handle, "--role", role]
    if role == "resident":
        cmd.extend(["--through", END])
    assert pilot.run(cmd) == 0


async def open_view(browser):
    browser.headers.pop("x-vademecum-view", None)
    access = await browser.get("/api/pilot/access")
    assert access.status_code == 200
    browser.headers["X-Vademecum-View"] = access.headers["x-vademecum-view"]


async def publish(director, title="Seminar", body="First record a prediction, then check it."):
    await open_view(director)
    reply = await director.post("/api/director/sources", headers=ORIGIN, json={
        "title": title, "source_kind": "note", "license": "institution_owned",
        "attribution": "Faculty teaching team", "rights_confirmed": True,
        "chunks": [{"locator": "Page 2", "body": body}],
    })
    assert reply.status_code == 201
    item = reply.json()
    published = await director.patch(f"/api/director/sources/{item['id']}", headers=ORIGIN,
                                     json={"status": "active", "revision": item["revision"]})
    assert published.status_code == 200


async def test_verified_invites_site_pause_graduation_and_login_change(hosted):
    web, store, _, app = hosted
    assert "verifies enrollment" in (await web.get("/login")).text
    async with (
        aclosing(await register_browser(web, store, "faculty")) as director,
        aclosing(await register_browser(web, store, "reader")) as reader,
    ):
        assert (await director.get("/api/pilot/access")).status_code == 403
        assert (await reader.get("/api/pilot/access")).status_code == 403
        assert app.state.workspaces.known() == []
        assert pilot.run(["--site", "east", "enroll", "--handle", "reader", "--role", "resident"]) == 2
        enroll("reader")
        enroll("faculty", "director")
        assert (await reader.get("/api/workspace/export")).status_code == 401
        assert (await reader.post("/api/flags", headers=ORIGIN, json={"text": "unbound"})).status_code == 401
        await open_view(director)
        await open_view(reader)
        assert pilot.run(["--site", "east", "enroll", "--handle", "reader", "--role", "director"]) == 2
        assert (await director.get("/api/learning-plan")).status_code == 403
        assert (await reader.get("/api/director/sources")).status_code == 403
        assert (await reader.post("/api/flags", json={"text": "unsafe"}, headers={"Origin": "https://elsewhere.invalid"})).status_code == 403
        await publish(director)
        assert app.state.workspaces.known() == []
        access = await reader.get("/api/pilot/access")
        view = {"X-Vademecum-View": access.headers["x-vademecum-view"]}
        assert (await reader.post("/api/flags", headers=ORIGIN | view, json={"text": "prediction"})).status_code == 201
        assert (await reader.get("/api/workspace/export")).headers["cache-control"] == "no-store"
        page = await reader.get("/api/workspace/export?format=page")
        assert page.headers["content-type"].startswith("text/html") and "prediction" in page.text
        assert page.headers["content-disposition"] == 'attachment; filename="vademecum.html"' and page.headers["cache-control"] == "no-store"
        async with aclosing(await register_browser(web, store, "second")) as other:
            enroll("second")
            await open_view(other)
            assert (await other.post("/api/flags", headers=ORIGIN | view, json={"text": "stale draft"})).status_code == 401
            assert (await other.get("/api/pilot/access", headers=view)).status_code == 401
            for form in ("", "?format=page"):
                assert (await other.get("/api/workspace/export" + form, headers=view)).status_code == 401
            assert (await other.get("/api/flags")).json() == []
        assert pilot.run(["--site", "east", "site-status", "suspended"]) == 0
        assert (await reader.get("/api/flags")).status_code == 403
        assert pilot.run(["--site", "east", "site-status", "active"]) == 0
        assert len((await reader.get("/api/flags")).json()) == 1
        assert pilot.run(["--site", "east", "member-status", "--handle", "reader", "graduated"]) == 0
        assert (await reader.get("/api/pilot/access")).status_code == 401
        assert (await director.get("/api/director/sources")).status_code == 200


async def test_a_graduate_signs_in_again_to_take_their_records_and_delete_them_and_nothing_else(hosted):
    web, store, internal, _ = hosted
    token = (await register_assistant(web, store, "reader", PASSPHRASE))["access_token"]
    login = await web.post("/login", data={"handle": "reader", "passphrase": PASSPHRASE}, headers=ORIGIN)
    assert login.status_code == 303
    early = await web.get("/api/pilot/access")
    assert early.status_code == 403 and early.json()["error"]["code"] == "not_enrolled"
    enroll("reader")
    # The tab that waited looks again and opens by itself.
    assert (await web.get("/api/pilot/access", headers={"X-Vademecum-View": early.headers["x-vademecum-view"]})).status_code == 200
    await open_view(web)
    assert (await web.post("/api/flags", headers=ORIGIN, json={"text": "prediction"})).status_code == 201
    assert pilot.run(["--site", "east", "member-status", "--handle", "reader", "graduated"]) == 0
    assert (await web.get("/api/pilot/access")).status_code == 401
    assert (await internal.get("/api/flags", headers={TOKEN_HEADER: token})).status_code == 401
    assert (await web.post("/login", data={"handle": "reader", "passphrase": PASSPHRASE}, headers=ORIGIN)).status_code == 303
    await open_view(web)
    assert (await web.get("/api/pilot/access")).json()["ended"] is True
    refused = await web.get("/api/flags")
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "access_ended"
    records = await web.get("/api/workspace/export")
    assert [flag["text"] for flag in records.json()["tables"]["knowledge_gap_flags"]] == ["prediction"]
    view = web.headers.pop("x-vademecum-view")
    assert (await web.get("/api/workspace/export")).status_code == 401
    # An assistant that is let in again after the end gets nothing.
    actor = store.load_token(web.cookies[COOKIE], "access").learner_id
    token = store.issue_tokens(client_id="assistant", scopes=["vademecum"], resource=MCP_ORIGIN + "/mcp",
                               access_ttl=60, refresh_ttl=60, learner_id=actor).access_token
    choice = {"confirm": "delete everything"}
    for method, path in (("GET", "/api/pilot/access"), ("GET", "/api/workspace/export"), ("DELETE", "/api/workspace")):
        reply = await internal.request(method, path, headers={TOKEN_HEADER: token}, json=choice)
        assert reply.status_code == 403 and reply.json()["error"]["code"] == "access_ended"
    deleted = await web.request("DELETE", "/api/workspace", headers=ORIGIN | {"X-Vademecum-View": view}, json=choice)
    assert deleted.json()["deleted"] and (await web.get("/api/pilot/access")).status_code == 401


async def test_assistant_only_sees_resident_tools_and_builds_from_an_actual_passage(hosted):
    web, store, internal, _ = hosted
    async with aclosing(await register_browser(web, store, "faculty")) as director:
        enroll("faculty", "director")
        await publish(director)
        actor = store.load_token(director.cookies[COOKIE], "access")
        token = store.issue_tokens(client_id="assistant", scopes=["vademecum"], resource=MCP_ORIGIN + "/mcp",
                                   access_ttl=60, refresh_ttl=60, learner_id=actor.learner_id).access_token
        assert (await internal.get("/api/director/sources", headers={TOKEN_HEADER: token})).status_code == 403
        token_for_director = store.issue_tokens(
            client_id="assistant", scopes=["vademecum"], resource=MCP_ORIGIN + "/mcp",
            access_ttl=600, refresh_ttl=600, learner_id=actor.learner_id).access_token

    token = (await register_assistant(web, store, "resident", PASSPHRASE))["access_token"]
    assistant = Assistant(web, token)
    await assistant.connect()
    await assistant.call_expecting_error("list_flags")
    enroll("resident")
    tools = _payload(await assistant.rpc("tools/list"))["result"]["tools"]
    assert {tool["name"] for tool in tools} == {
        "list_flags", "flag_knowledge_gap", "update_flag", "get_learning_plan", "add_learning_plan_item",
        "update_learning_plan_item", "list_learning_events", "list_board_scores", "record_board_score",
        "app_request", "open_vademecum", "get_learning_profile", "set_learning_profile", "build_gap_bundle", "resume_gap_bundle",
        "submit_gap_bundle", "check_gap_bundle", "submit_gap_bundle_check", "get_gap_bundle", "clear_gap",
        "review_source_proposals", "submit_source_proposal_review",
    }
    assert all(tool["inputSchema"]["additionalProperties"] is False for tool in tools)
    # What a resident is shown when their assistant asks to use one, and whether it has to ask each time.
    assert all(tool["title"] and "_" not in tool["title"] for tool in tools)
    assert {tool["name"] for tool in tools if not tool["annotations"]["readOnlyHint"]} == {
        "flag_knowledge_gap", "update_flag", "add_learning_plan_item", "update_learning_plan_item", "record_board_score",
        "app_request", "set_learning_profile", "submit_gap_bundle", "submit_gap_bundle_check", "clear_gap",
        "review_source_proposals", "submit_source_proposal_review",
    }
    assert not any(tool["annotations"]["destructiveHint"] or tool["annotations"]["openWorldHint"] for tool in tools)
    assert (await assistant.call("open_vademecum", {"view": "arxive"}))["view"] == "arxive"
    for path in ("/api/workspace/export", "/api/workspace/export?format=page", "/api/director/sources", "/api/flags/../director",
                 "/api/piles", "/api/today"):
        result = await assistant.call("app_request", {"method": "GET", "path": path})
        assert not result["ok"] and result["status"] == 403
    for form in ("", "?format=page"):
        assert (await internal.get("/api/workspace/export" + form, headers={TOKEN_HEADER: token})).status_code == 403
    assert (await internal.request("DELETE", "/api/workspace", headers={TOKEN_HEADER: token},
                                   json={"confirm": "delete everything"})).status_code == 403
    flag = await assistant.call("flag_knowledge_gap", {"text": "prediction"})
    gaps = await assistant.call("app_request", {"method": "GET", "path": "/api/pilot/gaps?page=0"})
    assert gaps["body"]["items"][0]["flag"]["id"] == flag["id"]
    look_for = {"flag_id": flag["id"], "words": ["prediction", "forecast", "guess", "estimate", "expectation"]}
    material = (await assistant.call("build_gap_bundle", look_for))["data"]
    # A client that cuts long output would show neither copy whole, so the texts go out once.
    sent = _payload(await assistant.rpc("tools/call", {"name": "build_gap_bundle", "arguments": look_for}))["result"]
    assert len(sent["content"]) == 1 and "structuredContent" not in sent
    assert material["sources"] == [{"handle": "E1", "title": "Seminar", "text": "First record a prediction, then check it."}]
    assert "doc_" not in str(material) and "Faculty teaching team" not in str(material)
    blocked = await assistant.call("app_request", {"method": "POST", "path": f"/api/flags/{flag['id']}/coverage"})
    assert not blocked["ok"] and blocked["status"] == 403
    # Refused input is described by field and rule. What was sent is never repeated.
    typed = "words a resident typed"
    refused = await assistant.call_expecting_error("submit_gap_bundle", {
        "flag_id": flag["id"], "turn": typed, "flashcards": [], "podcast_script": [{"speaker": "A", "text": typed}] * 2,
        "explanation": [{"text": typed * 40, "basis": typed}, {"text": typed, "basis": "new", "number": 7}],
    })
    assert refused.startswith("Not accepted. ") and typed not in refused and "http" not in refused and "7" not in refused.replace("700", "")
    for field in ("turn:", "explanation 1 basis:", "explanation 1 text:", "explanation 2: Extra inputs", "flashcards:"):
        assert field in refused, refused

    async def build(tool=assistant.call, **changes):
        turn = (await assistant.call("build_gap_bundle", look_for))["data"]["turn"]
        return await tool("submit_gap_bundle", {
            "flag_id": flag["id"], "turn": turn,
            "explanation": [
                {"text": "Commit to a prediction first.", "basis": "source", "handle": "E1", "quote": "First record a prediction, then check it."},
                {"text": "Comparing the two shows where your model was off.", "basis": "new"},
            ],
            "flashcards": [{"front": f"Step {name}?", "back": "Predict, then check.", "rests_on": [1]} for name in ("A", "B", "C")],
            "podcast_script": [{"speaker": speaker, "text": " ".join(["predict"] * 50)} for speaker in "AB" * 7], **changes})

    async def check(tool=assistant.call, **report):
        turn = (await assistant.call("check_gap_bundle", {"flag_id": flag["id"]}))["data"]["turn"]
        return await tool("submit_gap_bundle_check", {"flag_id": flag["id"], "turn": turn, "corrections": [], "missing": [], **report})

    # A rule that only the API knows is named, too, and so is an argument that no tool has.
    refused = await build(assistant.call_expecting_error, flashcards=[{"front": typed, "back": " ", "rests_on": [1]}] * 3)
    assert "flashcards 1 back: String should have at least 1 character." in refused and typed not in refused
    # An assistant that works from a script prints this and little else, so the reading rule is here.
    built = await build()
    assert built["status"] == "needs_check" and "read everything it returns" in built["next"]
    assert (await assistant.call("get_gap_bundle", {"flag_id": flag["id"]})) == {"status": "needs_check"}
    refused = await check(assistant.call_expecting_error, overall=typed)
    assert "It takes only: flag_id, turn, corrections, missing, beyond, outdated, pronunciations." in refused and typed not in refused
    # Everything the second check reports arrives.
    assert (await check(missing=["How to check it."]))["status"] == "held"
    await build(outdated=[{"handle": "E1", "note": "Write the prediction down at the bedside."}])
    fix = {"line": "S1", "why": "The order is wrong.", "text": "Predict before you check.", "handle": "E1", "quote": "First record a prediction"}
    again = await check(corrections=[fix, {"line": "C1", "why": "So is this one.", "back": "Predict before you check."}])
    assert again["status"] == "needs_check" and "nothing that changed has been checked" in again["next"]
    assert (await check(beyond=["C2"], outdated=[{"handle": "E1", "note": "Record the prediction in writing before any test."}])) == {"status": "ready"}
    sent = _payload(await assistant.rpc("tools/call", {"name": "get_gap_bundle", "arguments": {"flag_id": flag["id"]}}))["result"]
    assert len(sent["content"]) == 1 and "structuredContent" not in sent
    bundle = await assistant.call("get_gap_bundle", {"flag_id": flag["id"]})
    assert bundle["status"] == "ready" and bundle["explanation"][0]["source"] == "Seminar" and "read_by_faculty" not in bundle
    assert [card.get("beyond") for card in bundle["flashcards"]] == [None, True, None]
    # The recording plays in the resident's own browser. An assistant never receives it.
    sound = f"/api/flags/{flag['id']}/bundle/podcast"
    refused = await assistant.call("app_request", {"method": "GET", "path": sound})
    assert not refused["ok"] and refused["status"] == 403
    assert (await internal.get(sound, headers={TOKEN_HEADER: token})).status_code == 403
    login = await web.post("/login", data={"handle": "resident", "passphrase": PASSPHRASE}, headers=ORIGIN)
    assert login.status_code == 303
    await open_view(web)
    page = (await web.get(f"/api/flags/{flag['id']}/bundle")).json()
    assert page["podcast"]["audio"] == "unavailable" and page["read_by_faculty"] == 0
    assert (await web.get(sound)).status_code == 404
    own = next((store.path.parents[1] / "learners").glob("*/vademecum.sqlite3"))
    with closing(sqlite3.connect(own)) as db:
        bundle_id = db.execute("SELECT id FROM gap_bundles").fetchone()[0]
    (own.parent / "podcasts").mkdir()
    (own.parent / "podcasts" / f"{bundle_id}.mp3").write_bytes(b"recording")
    heard = await web.get(sound)
    assert heard.content == b"recording" and heard.headers["content-type"] == "audio/mpeg"
    assert heard.headers["cache-control"] == "no-store"
    assert (await web.get(sound, headers={"X-Vademecum-View": "another tab"})).status_code == 401
    await web.post("/logout", headers=ORIGIN)
    assert (await assistant.call("clear_gap", {"flag_id": flag["id"]}))["cleared"]
    assert (await assistant.call("list_learning_events"))["count"] == 1
    assert (await assistant.call("app_request", {"method": "GET", "path": "/api/arxive"}))["body"]["entries"][0]["title"] == "prediction"
    assert (await assistant.call("get_gap_bundle", {"flag_id": flag["id"]}))["status"] == "ready"  # To read again, and no more.
    await assistant.call_expecting_error("check_gap_bundle", {"flag_id": flag["id"]})
    # A resident's assistant cannot review proposals. A director's assistant can, and nothing else.
    await assistant.call_expecting_error("review_source_proposals")
    faculty = Assistant(web, token_for_director)
    await faculty.connect()
    # Opened in a chat, the desk tells a director where to manage the program.
    refused = await faculty.call("app_request", {"method": "GET", "path": "/api/pilot/access"})
    assert refused == {"ok": False, "status": 403, "error": {
        "code": "browser_only", "message": "Open the browser desk to manage your program."}}
    assert (await faculty.call("open_vademecum"))["in_browser"] == MCP_ORIGIN
    batch = (await faculty.call("review_source_proposals"))["data"]
    # Both notes about the source are there, and nothing the assistant taught of its own.
    assert {(p["kind"], p["text"]) for p in batch["proposals"]} == {
        ("correction", "Write the prediction down at the bedside."), ("correction", "Record the prediction in writing before any test.")}
    assert "kgf_" not in str(batch)
    verdict = lambda **said: {"turn": batch["turn"], "verdicts": [{"handle": p["handle"], **said} for p in batch["proposals"]]}
    refused = await faculty.call_expecting_error("submit_source_proposal_review", verdict(verdict="reject"))
    assert "Give a reason for a rejection" in refused
    done = await faculty.call("submit_source_proposal_review", verdict(verdict="accept"))
    assert (done["accepted"], done["rejected"], done["waiting"], done["totals"]["accepted"]) == (2, 0, 0, 2)
    await faculty.call_expecting_error("list_flags")


async def test_flagging_also_starts_the_bundle_and_a_retry_uses_the_same_turn(hosted, monkeypatch):
    web, store, _, _ = hosted
    async with aclosing(await register_browser(web, store, "faculty")) as director:
        enroll("faculty", "director")
        await publish(director)
    resident = Assistant(web, (await register_assistant(web, store, "resident", PASSPHRASE))["access_token"])
    enroll("resident")
    await resident.connect()
    schema = {tool["name"]: tool["inputSchema"] for tool in _payload(await resident.rpc("tools/list"))["result"]["tools"]}
    for name in ("flag_knowledge_gap", "update_flag"):
        assert "words" in schema[name]["required"]
        assert schema[name]["properties"]["words"] == schema["build_gap_bundle"]["properties"]["words"]
    ask = "flag_knowledge_gap"
    words = ["prediction", "forecast", "guess", "estimate", "expectation"]
    gap = {"text": "What should come before checking a prediction?", "topic": "Learning", "words": words}
    for bad in (words[:4], [" "] * 5, ["a"] * 21):
        assert "words" in await resident.call_expecting_error(ask, {**gap, "words": bad})
    assert (await resident.call("list_flags"))["count"] == 0
    raw = _payload(await resident.rpc("tools/call", {"name": ask, "arguments": gap}))["result"]
    assert len(raw["content"]) == 1 and "structuredContent" not in raw
    first = json.loads(raw["content"][0]["text"])
    assert first["saved"] and first["data"]["status"] == "ready_to_build"
    assert "submit_gap_bundle" in first["next"] and "submit_gap_bundle_check" in first["next"]
    assert first["data"]["sources"] == [{"handle": "E1", "title": "Seminar", "text": "First record a prediction, then check it."}]
    assert "doc_" not in str(first) and "Faculty teaching team" not in str(first)
    assert await resident.call(ask, gap) == first
    assert (await resident.call("list_flags"))["count"] == 1
    edited = await resident.call("update_flag", {"flag_id": first["id"], "text": "What follows prediction?", "words": words})
    assert edited["data"]["turn"] != first["data"]["turn"] and edited["ticket"] != first["ticket"]
    assert edited["data"]["gap"]["text"] == "What follows prediction?"
    await resident.call_expecting_error("resume_gap_bundle", {"ticket": first["ticket"]})
    legacy = await resident.call(ask, {"text": "The cached version of this tool"})
    assert legacy["saved"] and legacy["status"] == "choose_words" and "build_gap_bundle" in legacy["next"]
    assert (await resident.call("resume_gap_bundle", {"ticket": legacy["ticket"]}))["id"] == legacy["id"]
    # Lost contact with the records service between the save and returning passages.
    original = ApiClient.post

    async def disconnected(client, path, *args, **kwargs):
        if path.endswith("/bundle/start"):
            raise client._no_answer("timeout")
        return await original(client, path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(ApiClient, "post", disconnected)
        saved = await resident.call(ask, {**gap, "text": "Lost after saving"})
        assert saved["saved"] and "resume_gap_bundle" in saved["next"]
    again = await resident.call("resume_gap_bundle", {"ticket": saved["ticket"]})
    assert again["gap"]["text"] == "Lost after saving"
    assert (await resident.call("list_flags"))["count"] == 3


async def test_browser_requests_reach_only_the_residents_own_chat_once(hosted):
    web, store, _, _ = hosted
    resident = Assistant(web, (await register_assistant(web, store, "resident", PASSPHRASE))["access_token"])
    peer = Assistant(web, (await register_assistant(web, store, "peer", PASSPHRASE))["access_token"])
    for name, app in (("resident", resident), ("peer", peer)):
        enroll(name)
        await app.connect()
    assert (await web.post("/login", data={"handle": "resident", "passphrase": PASSPHRASE}, headers=ORIGIN)).status_code == 303
    await open_view(web)
    text = "A question sent only when the right resident asks"
    saved = (await web.post("/api/flags", headers=ORIGIN, json={"text": text})).json()
    ticket = saved["bundle_request"]["ticket"]
    assert "ticket" not in await peer.call("open_vademecum")
    await peer.call_expecting_error("resume_gap_bundle", {"ticket": ticket})
    offer = {"method": "POST", "path": "/api/pilot/bundle-requests/offer", "body": {}}
    assert (await peer.call("app_request", {**offer, "body": {"ticket": ticket}}))["body"] == {"ticket": None}
    opened, widget = await asyncio.gather(resident.call("open_vademecum"), resident.call("app_request", offer))
    assert [opened.get("ticket"), widget["body"]["ticket"]].count(ticket) == 1
    assert text not in str((opened, widget)) and saved["id"] not in str((opened, widget))
    assert "ticket" not in await resident.call("open_vademecum")
    assert (await resident.call("resume_gap_bundle", {"ticket": ticket}))["gap"]["text"] == text
    # The embedded save goes to that particular chat, never the next chat opened somewhere else.
    frame = await resident.call("app_request", {"method": "POST", "path": "/api/flags", "body": {"text": "In a chat"}})
    request = frame["body"]["bundle_request"]
    assert (await resident.call("app_request", offer))["body"]["ticket"] is None
    claim = {**offer, "body": {"ticket": request["ticket"]}}
    assert (await resident.call("app_request", claim))["body"]["ticket"] == request["ticket"]
    assert (await resident.call("app_request", claim))["body"]["ticket"] is None
    assert (await resident.call("list_flags"))["count"] == 2


async def test_no_result_is_longer_than_what_an_assistant_sees(hosted):
    """A client that shows 40,000 bytes of one result cuts off the rest. Every text here is as long as it may be."""
    web, store, _, _ = hosted
    long = lambda length: ("Observe – " * (length // 10)).strip()  # Every tenth sign takes three bytes.
    words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]

    async def sent(assistant, name, **arguments):
        result = _payload(await assistant.rpc("tools/call", {"name": name, "arguments": arguments}))["result"]
        assert not result.get("isError"), result
        text = result["content"][0]["text"]
        assert len(text.encode()) + wire(result.get("structuredContent")) < 40_000, name  # Some go out twice.
        return json.loads(text)

    faculty = Assistant(web, (await register_assistant(web, store, "reviewer", PASSPHRASE))["access_token"])
    resident = Assistant(web, (await register_assistant(web, store, "resident", PASSPHRASE))["access_token"])
    enroll("reviewer", "director")
    enroll("resident")
    async with aclosing(await register_browser(web, store, "faculty")) as director:
        enroll("faculty", "director")
        for word in words:
            await publish(director, title=f"{word} {long(190)}", body=f"{word} syndrome. {long(2900)}")
    await faculty.connect()
    await resident.connect()
    await sent(resident, "set_learning_profile", preferences=long(1200), podcast_minutes=20)
    assert (await sent(resident, "get_learning_profile"))["podcast_minutes"] == 20
    flag = (await sent(resident, "flag_knowledge_gap", text=long(4000), topic=long(120), words=words))["id"]
    own = next((store.path.parents[1] / "learners").glob("*/vademecum.sqlite3"))
    with closing(sqlite3.connect(own)) as db, db:
        db.executemany("INSERT INTO knowledge_gap_flags (id, text, topic, created_at, updated_at) VALUES (?, ?, ?, ?, '')", [
            (f"kgf_{n}", long(4000), long(120), f"2026-01-{n:02}") for n in range(1, 31)])
        db.executemany("INSERT INTO learning_events (id, flag_id, event_type, outcome, created_at)"
                       " VALUES (?, ?, 'review', 'completed', ?)", [(f"evt_{n:032}", flag, f"2026-{n:04}") for n in range(400)])
        db.executemany("INSERT INTO board_scores (id, exam_name, score_label, taken_on, created_at) VALUES (?, ?, ?, ?, '')", [
            (f"score_{n:032}", long(200), long(100), f"2026-{n:04}") for n in range(200)])

    # The newest come first, and the result says how many more there are. A list that fits says nothing of the kind.
    lists = {"list_flags": (31, flag), "list_learning_events": (400, f"evt_{399:032}"), "list_board_scores": (200, f"score_{199:032}")}
    for name, (every, newest) in lists.items():
        found = await sent(resident, name)
        assert found["items"][0]["id"] == newest and found["count"] == len(found["items"]) > 5
        assert found["count"] + found["older_not_shown"] == every
    assert (await sent(resident, "list_flags", status="open", limit=2))["older_not_shown"] == 29
    assert await sent(resident, "list_flags", status="addressed") == {"count": 0, "items": []}
    assert await sent(resident, "list_learning_events", flag_id="kgf_1") == {"count": 0, "items": []}

    material = (await sent(resident, "build_gap_bundle", flag_id=flag, words=words))["data"]
    handles = [source["handle"] for source in material["sources"]] * 5
    await sent(resident, "submit_gap_bundle", flag_id=flag, turn=material["turn"],
               explanation=[{"text": long(700), "basis": "source", "handle": handle, "quote": long(500)} for handle in handles[:16]],
               flashcards=[{"front": long(300), "back": long(700), "rests_on": [1]}] * 12,
               podcast_script=[{"speaker": "A", "text": ("Electrocardiography – " * 54).strip(), "rests_on": [1]}] * 34,
               outdated=[{"handle": handle, "note": f"{n} {long(390)}"} for n, handle in enumerate(handles[:20])])
    part = (await sent(resident, "check_gap_bundle", flag_id=flag))["data"]
    while "turn" not in part:
        part = (await sent(resident, "check_gap_bundle", flag_id=flag, after=re.search(r"after='(.+?)'", part["read"])[1]))["data"]
    done = await sent(resident, "submit_gap_bundle_check", flag_id=flag, turn=part["turn"], corrections=[], missing=[])
    assert done == {"status": "ready"}

    # The podcast's script is left out first, then the cards, the quotes and the explanation, each only if the rest is still
    # too long. Letters of two or three bytes make it that long. The result says where the parts are.
    on_the_desk, bundles, left_out = "Too long for this result. The resident's desk shows it in full.", [], []
    for change in (None, "explanation = json_set(replace(explanation, 'Observe', 'ööööööö'), '$[15].basis', 'new')",
                   "explanation = replace(explanation, 'ö', '–')", "explanation = json_array(json_extract(explanation, '$[0]'))",
                   "podcast_script = json_array(json_extract(podcast_script, '$[0]'))"):
        with closing(sqlite3.connect(own)) as db, db:
            if change:
                db.execute(f"UPDATE gap_bundles SET {change}")
        bundles.append(bundle := await sent(resident, "get_gap_bundle", flag_id=flag))
        parts = {"script": bundle["podcast"]["script"], "cards": bundle["flashcards"], "explanation": bundle["explanation"]}
        left_out.append([name for name, part in parts.items() if part == on_the_desk])
    assert left_out == [["script", "cards"], ["script", "cards"], ["script", "cards", "explanation"], ["script"], []]
    quotes = [[line["quote"] for line in bundle["explanation"]] for bundle in bundles[:2]]
    assert on_the_desk not in quotes[0] and quotes[1] == [on_the_desk] * 15 + [None]  # The assistant's own line quotes nothing.

    while (batch := (await sent(faculty, "review_source_proposals"))["data"])["status"] != "empty":
        await sent(faculty, "submit_source_proposal_review", turn=batch["turn"], verdicts=[
            {"handle": proposal["handle"], "verdict": "accept"} for proposal in batch["proposals"]])


async def test_an_assistant_that_saves_only_the_notes_keeps_the_podcast_length(hosted):
    web, store, _, _ = hosted
    assistant = Assistant(web, (await register_assistant(web, store, "resident", PASSPHRASE))["access_token"])
    enroll("resident")
    await assistant.connect()

    async def save(**arguments):
        saved = await assistant.call("set_learning_profile", arguments)
        return saved["preferences"], saved["podcast_minutes"]

    assert await save(preferences="Short sentences.") == ("Short sentences.", 5)
    assert await save(preferences="Short sentences.", podcast_minutes=9) == ("Short sentences.", 9)
    assert await save(preferences="Tables first.") == ("Tables first.", 9)
    assert await save(preferences="Tables first.", podcast_minutes=5) == ("Tables first.", 5)
    for minutes in (1, 21):
        await assistant.call_expecting_error("set_learning_profile", {"preferences": "", "podcast_minutes": minutes})


async def test_the_plan_an_assistant_reads_fits_one_result_and_the_desk_gets_all_of_it(hosted):
    web, store, _, app = hosted
    assistant = Assistant(web, (await register_assistant(web, store, "resident", PASSPHRASE))["access_token"])
    enroll("resident")
    await assistant.connect()
    with closing(connect(app.state.common_database_path)) as db:
        for number in range(300):
            curriculum.add_objective(db, "east", title=f"Objective {number:03}", terms="masking")

    async def shown(name="get_learning_plan", **arguments):
        sent = _payload(await assistant.rpc("tools/call", {"name": name, "arguments": arguments}))["result"]
        assert len(sent["content"]) == 1 and "structuredContent" not in sent
        text = sent["content"][0]["text"]
        assert len(text.encode()) < 40_000
        return json.loads(text)

    refused = await assistant.call_expecting_error("add_learning_plan_item", {"title": "Read", "due_on": "after Easter"})
    assert "Use the goal date in YYYY-MM-DD format." in refused and "Easter" not in refused
    done = await assistant.call("add_learning_plan_item", {"title": "Finished", "due_on": "2027-03-03"})
    done = await shown("update_learning_plan_item", item_id=done["id"], status="completed", due_on="")
    assert (done["status"], done["due_on"]) == ("completed", None)
    await assistant.call("add_learning_plan_item", {"title": "Open goal"})
    plan = await shown()
    assert [item["title"] for item in plan["items"]] == ["Open goal", "Finished", *(f"Objective {n:03}" for n in range(40))]
    assert (plan["own_goals_total"], plan["program_objectives_total"]) == (2, 300)
    assert await shown("update_learning_plan_item", item_id=done["id"]) == plan
    # Many long goals leave no room for the rest, and the totals say that there is more.
    for _ in range(20):
        await assistant.call("add_learning_plan_item", {"title": "Long goal", "description": "é" * 2000})
    plan = await shown()
    titles = [item["title"] for item in plan["items"]]
    assert titles[0] == "Open goal" and len(titles) > 5 and set(titles[1:]) == {"Long goal"}
    assert (plan["own_goals_total"], plan["program_objectives_total"]) == (22, 300)
    whole = await assistant.call("app_request", {"method": "GET", "path": "/api/learning-plan"})
    assert len(whole["body"]["items"]) == 322


async def test_a_failure_inside_a_tool_is_not_blamed_on_the_caller():
    server, typed = Server("Vademecum"), "words a resident typed"

    class Reply(BaseModel):
        count: int

    @server.tool()
    async def measure(count: int) -> dict:
        return Reply(count=typed).model_dump()

    with pytest.raises(UnexpectedToolError) as crash:
        await server.call_tool("measure", {"count": 1})
    with pytest.raises(ToolError, match="Not accepted. count: ") as refused:
        await server.call_tool("measure", {"count": typed})
    with pytest.raises(ToolError, match="takes only: count") as unknown:
        await server.call_tool("measure", {"count": 1, typed: 1})
    assert not any(typed in str(found.value) for found in (crash, refused, unknown))


async def test_offline_restore_separates_sites_and_residents_and_never_reuses_sessions(tmp_path, monkeypatch):
    source, recovery = tmp_path / "original", tmp_path / "recovery"
    async with start_stack(source, monkeypatch) as (web, store, _, _):
        async with (
            aclosing(await register_browser(web, store, "faculty")) as director,
            aclosing(await register_browser(web, store, "reader")) as reader,
            aclosing(await register_browser(web, store, "visitor")) as visitor,
        ):
            enroll("reader")
            enroll("faculty", "director")
            assert pilot.run(["--site", "west", "create-site", "--name", "West"]) == 0
            assert pilot.run(["--site", "west", "enroll", "--handle", "visitor", "--role", "resident", "--through", END]) == 0
            await publish(director)
            await open_view(visitor)
            await open_view(reader)
            await visitor.post("/api/flags", json={"text": "separate"}, headers=ORIGIN)
            draft = await reader.post("/api/flags", json={"text": "prediction"}, headers=ORIGIN)
            flag_path = "/api/flags/" + draft.json()["id"]
            old_session = reader.cookies[COOKIE]
    # Both servers and every writer are stopped before the copy. The original is left alone.
    shutil.copytree(source, recovery)
    async with start_stack(recovery, monkeypatch, restored=True) as (web, _, internal, _):
        assert (await internal.get("/api/flags", headers={TOKEN_HEADER: old_session})).status_code == 401
        for user in ("visitor", "reader", "faculty"):
            login = await web.post("/login", data={"handle": user, "passphrase": PASSPHRASE}, headers=ORIGIN)
            assert login.status_code == 303
            await open_view(web)
            if user == "visitor":
                assert (await web.get(flag_path)).status_code == 404
                assert (await web.get("/api/flags")).json()[0]["text"] == "separate"
                assert (await web.get("/api/knowledge/search?q=prediction")).status_code == 404
            elif user == "reader":
                found = await web.post(flag_path + "/bundle/start", json={"words": ["prediction", "forecast", "guess", "estimate", "result"]}, headers=ORIGIN)
                assert found.json()["sources"][0]["text"] == "First record a prediction, then check it."
                assert "Faculty teaching team" not in found.text and "doc_" not in found.text
                tables = (await web.get("/api/workspace/export")).json()["tables"]
                assert [f["text"] for f in tables["knowledge_gap_flags"]] == ["prediction"]
                deleted = await web.request("DELETE", "/api/workspace", json={"confirm": "delete everything"}, headers=ORIGIN)
                assert deleted.status_code == 200
                assert (await web.get(flag_path)).status_code == 401
            else:
                assert (await web.get("/api/flags")).status_code == 403
                assert (await web.get("/api/director/sources")).json()[0]["status"] == "active"
            await web.post("/logout", headers=ORIGIN)
    assert len(list((source / "learners").iterdir())) == 2
    assert len(list((recovery / "learners").iterdir())) == 1
