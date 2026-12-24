"""Exercise actual invitation, OAuth, gateway, operator and resident boundaries."""

import shutil
import sqlite3
from contextlib import aclosing, asynccontextmanager, closing
from datetime import date, timedelta

import httpx
import pytest
from tests.mcp_support import API_ORIGIN, MCP_ORIGIN, PASSPHRASE
from tests.test_mcp_desk import sign_up as register_browser
from tests.test_mcp_tenancy import Assistant, _payload, sign_up as register_assistant

from vademecum import pilot
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.tenancy import SharedStoreResolver
from vademecum_mcp.api_client import TOKEN_HEADER, ApiClient
from vademecum_mcp.auth.store import AccessStore
from vademecum_mcp.config import McpSettings
from vademecum_mcp.desk import COOKIE
from vademecum_mcp.server import build_http_app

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
async def start_stack(data, monkeypatch, *, restored=False):
    cfg = Settings(data_dir=data, tenancy="multi", model_provider="host", pilot_enabled=True, literature_enabled=False)
    proxy = McpSettings(data_dir=data, mcp_public_url=MCP_ORIGIN, tenancy="multi", pilot_enabled=True)
    proxy.prepare()
    monkeypatch.setattr(pilot, "get_settings", lambda: cfg)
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


async def publish(director):
    await open_view(director)
    reply = await director.post("/api/director/sources", headers=ORIGIN, json={
        "title": "Seminar", "source_kind": "note", "license": "institution_owned",
        "attribution": "Faculty teaching team", "rights_confirmed": True,
        "chunks": [{"locator": "Page 2", "body": "First record a prediction, then check it."}],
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
        async with aclosing(await register_browser(web, store, "second")) as other:
            enroll("second")
            await open_view(other)
            assert (await other.post("/api/flags", headers=ORIGIN | view, json={"text": "stale draft"})).status_code == 401
            assert (await other.get("/api/pilot/access", headers=view)).status_code == 401
            assert (await other.get("/api/workspace/export", headers=view)).status_code == 401
            assert (await other.get("/api/flags")).json() == []
        assert pilot.run(["--site", "east", "site-status", "suspended"]) == 0
        assert (await reader.get("/api/flags")).status_code == 403
        assert pilot.run(["--site", "east", "site-status", "active"]) == 0
        assert len((await reader.get("/api/flags")).json()) == 1
        assert pilot.run(["--site", "east", "member-status", "--handle", "reader", "graduated"]) == 0
        assert (await reader.get("/api/pilot/access")).status_code == 401
        assert (await director.get("/api/director/sources")).status_code == 200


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
        "app_request", "open_vademecum", "get_learning_profile", "set_learning_profile", "build_gap_bundle",
        "submit_gap_bundle", "check_gap_bundle", "submit_gap_bundle_check", "get_gap_bundle", "clear_gap",
        "review_source_proposals", "submit_source_proposal_review",
    }
    assert (await assistant.call("open_vademecum", {"view": "arxive"}))["view"] == "arxive"
    for path in ("/api/workspace/export", "/api/director/sources", "/api/flags/../director", "/api/piles", "/api/today"):
        result = await assistant.call("app_request", {"method": "GET", "path": path})
        assert not result["ok"] and result["status"] == 403
    assert (await internal.get("/api/workspace/export", headers={TOKEN_HEADER: token})).status_code == 403
    assert (await internal.request("DELETE", "/api/workspace", headers={TOKEN_HEADER: token},
                                   json={"confirm": "delete everything"})).status_code == 403
    flag = await assistant.call("flag_knowledge_gap", {"text": "prediction"})
    gaps = await assistant.call("app_request", {"method": "GET", "path": "/api/pilot/gaps?page=0"})
    assert gaps["body"]["items"][0]["flag"]["id"] == flag["id"]
    material = (await assistant.call("build_gap_bundle", {"flag_id": flag["id"]}))["data"]
    assert material["sources"] == [{"handle": "E1", "title": "Seminar", "text": "First record a prediction, then check it."}]
    assert "doc_" not in str(material) and "Faculty teaching team" not in str(material)
    blocked = await assistant.call("app_request", {"method": "POST", "path": f"/api/flags/{flag['id']}/coverage"})
    assert not blocked["ok"] and blocked["status"] == 403
    built = await assistant.call("submit_gap_bundle", {
        "flag_id": flag["id"], "turn": material["turn"],
        "explanation": [
            {"text": "Commit to a prediction first.", "basis": "source", "handle": "E1", "quote": "First record a prediction, then check it."},
            {"text": "Comparing the two shows where your model was off.", "basis": "new"},
        ],
        "flashcards": [{"front": f"Step {n}?", "back": "Predict, then check."} for n in range(3)],
        "podcast_script": [{"speaker": speaker, "text": " ".join(["predict"] * 50)} for speaker in "AB" * 5],
    })
    assert built == {"status": "needs_check"}
    assert (await assistant.call("get_gap_bundle", {"flag_id": flag["id"]})) == {"status": "needs_check"}
    review = (await assistant.call("check_gap_bundle", {"flag_id": flag["id"]}))["data"]
    assert (await assistant.call("submit_gap_bundle_check", {"flag_id": flag["id"], "turn": review["turn"], "overall": "sound"})) == {"status": "ready"}
    bundle = await assistant.call("get_gap_bundle", {"flag_id": flag["id"]})
    assert bundle["status"] == "ready" and bundle["explanation"][0]["source"] == "Seminar"
    # The recording plays in the resident's own browser. An assistant never receives it.
    sound = f"/api/flags/{flag['id']}/bundle/podcast"
    refused = await assistant.call("app_request", {"method": "GET", "path": sound})
    assert not refused["ok"] and refused["status"] == 403
    assert (await internal.get(sound, headers={TOKEN_HEADER: token})).status_code == 403
    login = await web.post("/login", data={"handle": "resident", "passphrase": PASSPHRASE}, headers=ORIGIN)
    assert login.status_code == 303
    await open_view(web)
    assert (await web.get(f"/api/flags/{flag['id']}/bundle")).json()["podcast"]["audio"] == "unavailable"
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
    await assistant.call_expecting_error("get_gap_bundle", {"flag_id": flag["id"]})
    # A resident's assistant cannot review proposals. A director's assistant can, and nothing else.
    await assistant.call_expecting_error("review_source_proposals")
    faculty = Assistant(web, token_for_director)
    await faculty.connect()
    batch = (await faculty.call("review_source_proposals"))["data"]
    assert batch["proposals"][0]["text"] == "Comparing the two shows where your model was off."
    assert "prediction" not in str(batch["proposals"][0]["text"]) and "kgf_" not in str(batch)
    done = await faculty.call("submit_source_proposal_review", {"turn": batch["turn"], "verdicts": [{"handle": "P1", "verdict": "accept"}]})
    assert done == {"accepted": 1, "rejected": 0, "left_for_a_person": 0}
    await faculty.call_expecting_error("list_flags")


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
                found = await web.post(flag_path + "/bundle/start", json={}, headers=ORIGIN)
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
