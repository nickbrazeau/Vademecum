"""What someone signed in does about their own sign-in: another passphrase, and signing out everywhere."""

import logging
import threading
import time
from contextlib import aclosing, asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from vademecum_mcp.auth import consent
from vademecum_mcp.auth import store as access
from vademecum_mcp.auth.store import InviteError
from vademecum_mcp.config import McpSettings
from vademecum_mcp.desk import COOKIE

from tests.mcp_support import MCP_ORIGIN, PASSPHRASE
from tests.test_assistant_sign_in import approve, attempt, connect, renew
from tests.test_mcp_auth import initialize
from tests.test_mcp_desk import sign_up
from tests.test_pilot_gateway import ORIGIN, enroll, hosted, open_view  # noqa: F401 - fixtures

pytestmark = pytest.mark.anyio
NEW = "another long passphrase"
ELSEWHERE = "198.51.100.7"
EVERYTHING = {"confirm": "delete everything"}


@asynccontextmanager
async def at_the_desk(web, store, handle="reader", role="resident"):
    """Someone new, in a browser of their own."""
    async with aclosing(await sign_up(web, store, handle)) as browser:
        enroll(handle, role)
        await open_view(browser)
        yield browser


@asynccontextmanager
async def second_browser(web, handle="reader"):
    async with httpx.AsyncClient(transport=web._transport, base_url=MCP_ORIGIN) as browser:
        assert (await browser.post("/login", data={"handle": handle, "passphrase": PASSPHRASE}, headers=ORIGIN)).status_code == 303
        await open_view(browser)
        yield browser


def change(browser, current=PASSPHRASE, new=NEW, again=None, headers=ORIGIN):
    form = {"passphrase": current, "new_passphrase": new, "new_passphrase_again": new if again is None else again}
    return browser.put("/api/passphrase", data=form, headers=headers)


def use_code(web, code, secret):
    """Someone types the operator's code and a new passphrase at the sign-in page."""
    form = {"action": "register", "invite": code, "new_handle": "reader", "new_passphrase": secret, "new_passphrase_again": secret}
    return attempt(web, ELSEWHERE, "", **form)


async def test_a_new_passphrase_ends_everything_but_this_browser(hosted, caplog):  # noqa: F811
    web, store, _, _ = hosted
    async with at_the_desk(web, store) as reader, at_the_desk(web, store, "visitor") as visitor, second_browser(web) as phone:
        (app, mine), (_, theirs) = await connect(web, "reader"), await connect(web, "visitor")
        given = store.create_invite(handle="reader")               # By the operator, for a passphrase thought lost.
        before = reader.cookies[COOKIE]
        caplog.clear()  # Check just the change, even when the test runner logs the preceding sign-ins.
        with caplog.at_level(logging.DEBUG, logger="vademecum_mcp"):
            changed = await change(reader)
        assert changed.status_code == 204 and {"httponly", "samesite=strict"} <= set(changed.headers["set-cookie"].lower().split("; "))
        assert [line.getMessage() for line in caplog.records if line.name.startswith("vademecum")] == ["passphrase_changed"]
        # The open page goes on without being loaded again. Whoever has the old session does not.
        assert (await reader.get("/api/flags")).status_code == 200
        assert (await reader.get("/api/assistants")).json()["items"] == []
        assert reader.cookies[COOKIE] != before and store.load_token(before, "access") is None
        assert (await phone.get("/api/flags")).status_code == 401
        assert (await initialize(web, mine.json()["access_token"])).status_code == 401
        assert (await renew(web, app, mine.json()["refresh_token"])).status_code == 400
        assert (await visitor.get("/api/flags")).status_code == 200
        assert (await initialize(web, theirs.json()["access_token"])).status_code == 200
        assert [await attempt(web, ELSEWHERE, secret) for secret in (PASSPHRASE, NEW)] == [200, 303]
        assert await use_code(web, given, PASSPHRASE) == 200 and await attempt(web, ELSEWHERE, NEW) == 303


@pytest.mark.parametrize(("act", "step"), [
    ("a sign-in", "verify_passphrase"), ("a sign-in", "issue_tokens"), ("an approval", "create_code"),
    ("an assistant's first tokens", "issue_tokens"), ("an assistant's next tokens", "issue_tokens"),
])
async def test_nothing_that_opens_while_a_passphrase_is_replaced_outlasts_the_change(hosted, monkeypatch, act, step):  # noqa: F811
    """Someone else has the old one. The change comes between two steps of theirs, or has to wait until both are done."""
    web, store, _, _ = hosted
    place = access.pp if step == "verify_passphrase" else store
    goes_on = getattr(place, step)
    change = threading.Thread(target=consent.replace_passphrase,
                              args=(store, "reader", {"new_passphrase": NEW, "new_passphrase_again": NEW}))

    def meanwhile(*args, **more):
        monkeypatch.setattr(place, step, goes_on)
        change.start()
        change.join(0.5)
        return goes_on(*args, **more)

    async with at_the_desk(web, store):
        (_, form), (app, tokens) = await approve(web), await connect(web)
        monkeypatch.setattr(place, step, meanwhile)
        await {"a sign-in": lambda: attempt(web, ELSEWHERE, PASSPHRASE),
               "an approval": lambda: approve(web),
               "an assistant's first tokens": lambda: web.post("/token", data=form),
               "an assistant's next tokens": lambda: renew(web, app, tokens.json()["refresh_token"])}[act]()
        change.join()
        with store._lock:
            assert [store._conn.execute(f"SELECT count(*) FROM {left}").fetchone()[0]
                    for left in ("tokens WHERE revoked = 0", "authorization_codes")] == [0, 0]
        assert [await attempt(web, ELSEWHERE, secret) for secret in (PASSPHRASE, NEW)] == [200, 303]


async def test_a_wrong_current_passphrase_counts_like_a_wrong_sign_in(hosted):  # noqa: F811
    web, store, _, _ = hosted
    async with at_the_desk(web, store) as reader:
        for _ in range(access.LOCKOUT_ATTEMPTS):
            wrong = await change(reader, "not the passphrase")
            assert wrong.status_code == 422 and wrong.json()["error"]["message"] == "Your current passphrase is not right."
        locked = await change(reader)
        assert locked.status_code == 429 and "Try again in 15 minute(s)" in locked.json()["error"]["message"]
        assert await attempt(web, "127.0.0.1", PASSPHRASE) == 429              # The sign-in page counts the same tries.
        assert await attempt(web, ELSEWHERE, PASSPHRASE) == 303
        assert (await reader.get("/api/flags")).status_code == 200             # The desk stays open.


async def test_a_new_passphrase_that_cannot_be_used_changes_nothing(hosted):  # noqa: F811
    web, store, _, _ = hosted
    async with at_the_desk(web, store) as reader, second_browser(web) as phone:
        given = store.create_invite(handle="reader")                           # By the operator. It still works afterwards.
        for _ in range(access.LOCKOUT_ATTEMPTS + 1):                           # A typing mistake is no guess at a secret.
            refused = await change(reader, "not looked at", again=NEW + "x")
            assert refused.status_code == 422 and refused.json()["error"]["message"] == "The two passphrases did not match."
        for new in ("short", ""):
            refused = await change(reader, new=new)
            assert refused.status_code == 422 and refused.json()["error"]["message"] == "Use at least 12 characters."
        assert "set-cookie" not in refused.headers
        for browser in (reader, phone):
            assert (await browser.get("/api/flags")).status_code == 200
        assert await attempt(web, ELSEWHERE, PASSPHRASE) == 303
        assert await use_code(web, given, NEW) == 303


async def test_a_change_that_another_one_overtakes_says_that_the_current_passphrase_is_not_right(hosted, monkeypatch):  # noqa: F811
    web, store, _, _ = hosted
    use, late = store.redeem_invite, "a passphrase that came late"

    def overtaken(**code):
        monkeypatch.setattr(store, "redeem_invite", use)
        consent.replace_passphrase(store, "reader", {"new_passphrase": NEW, "new_passphrase_again": NEW})
        return use(**code)

    async with at_the_desk(web, store) as reader:
        monkeypatch.setattr(store, "redeem_invite", overtaken)                 # Another browser, between two steps of this one.
        refused = await change(reader, new=late)
        assert refused.status_code == 422 and refused.json()["error"]["message"] == "Your current passphrase is not right."
        assert "set-cookie" not in refused.headers
        assert [await attempt(web, ELSEWHERE, secret) for secret in (PASSPHRASE, late, NEW)] == [200, 200, 303]


def test_nobody_comes_back_with_a_new_passphrase_after_being_shut_out(tmp_path):
    store = access.AccessStore(tmp_path / "access.sqlite3")
    store.redeem_invite(code=store.create_invite(), handle="reader", passphrase=PASSPHRASE)
    store.disable_learner("reader")                                            # Just after the current one was checked.
    form = {"new_passphrase": NEW, "new_passphrase_again": NEW}
    assert isinstance(consent.replace_passphrase(store, "reader", form), InviteError)
    assert store.list_learners()[0].disabled and store.authenticate(handle="reader", passphrase=NEW) is None
    store.close()


async def test_only_the_person_at_the_desk_changes_a_passphrase_or_signs_out_everywhere(hosted):  # noqa: F811
    web, store, _, _ = hosted
    async with at_the_desk(web, store) as reader, at_the_desk(web, store, "visitor") as visitor:
        assistant = (await connect(web))[1].json()["access_token"]
        own, other = ({"X-Vademecum-View": browser.headers["X-Vademecum-View"]} for browser in (reader, visitor))
        session = {"Cookie": f"{COOKIE}={reader.cookies[COOKIE]}"}
        for headers, status in (
            (session | own | {"Origin": "https://elsewhere.example"}, 403),
            (session | own | {"Origin": "null"}, 403),
            (session | own | {"Sec-Fetch-Site": "cross-site"}, 403),
            (session | ORIGIN, 401),                                           # A tab that does not say whose it is,
            (session | ORIGIN | other, 401),                                   # or that is still someone else's.
            (own | ORIGIN, 401),
            (own | ORIGIN | {"Authorization": f"Bearer {assistant}"}, 401),
            (own | ORIGIN | {"Cookie": f"{COOKIE}={assistant}"}, 401),
        ):
            assert (await change(web, headers=headers)).status_code == status, headers
            assert (await web.delete("/api/browsers", headers=headers)).status_code == status, headers
        assert (await reader.get("/api/flags")).status_code == 200 and (await initialize(web, assistant)).status_code == 200
        assert await attempt(web, ELSEWHERE, PASSPHRASE) == 303


async def test_signing_out_everywhere_ends_ones_own_browsers_and_nothing_else(hosted):  # noqa: F811
    web, store, _, _ = hosted
    async with (at_the_desk(web, store) as reader, second_browser(web) as phone,
                at_the_desk(web, store, "faculty", "director") as director):
        assistant = (await connect(web))[1].json()["access_token"]
        # The form on the page of a personal copy cannot say whose tab it is, so the hosted desk does not take it.
        assert (await reader.post("/logout/everywhere", headers=ORIGIN)).headers["location"] == "/login"
        assert (await phone.get("/api/flags")).status_code == 200
        out = await reader.delete("/api/browsers", headers=ORIGIN)
        assert out.status_code == 204 and COOKIE not in reader.cookies
        assert (await phone.get("/api/flags")).status_code == 401
        assert (await initialize(web, assistant)).status_code == 200
        # A director has the same page.
        assert (await director.get("/api/director/sources")).status_code == 200
        assert (await change(director)).status_code == 204
        assert (await director.get("/api/director/sources")).status_code == 200
        assert (await director.delete("/api/browsers", headers=ORIGIN)).status_code == 204
        assert (await director.get("/api/director/sources")).status_code == 401


async def test_after_a_session_that_ran_out_the_sign_in_page_says_that_the_records_are_kept(hosted, monkeypatch):  # noqa: F811
    web, store, _, _ = hosted
    told, lasts = "Your sign-in ended. Your records are kept.", McpSettings.model_fields["mcp_desk_session_ttl"].default

    async def sent_away(browser):
        assert (await browser.get("/tutor")).headers["location"] == "/login"
        return (await browser.get("/login")).text

    async with (at_the_desk(web, store) as reader, at_the_desk(web, store, "visitor") as visitor,
                at_the_desk(web, store, "leaver") as leaver):
        assert (await reader.get("/login")).headers["location"] == "/"
        again = await reader.post("/login", data={"handle": "reader", "passphrase": PASSPHRASE}, headers=ORIGIN)
        assert f"max-age={lasts + 86_400};" in again.headers["set-cookie"].lower()    # A day longer than the session itself.
        await visitor.post("/logout", headers=ORIGIN)
        assert told not in await sent_away(visitor)                                  # They ended it themselves.
        monkeypatch.setattr(access, "time", SimpleNamespace(time=lambda: time.time() + lasts + 60))
        async with second_browser(web, "leaver") as phone:
            assert told in await sent_away(reader) and told in await sent_away(leaver)
            assert (await reader.get("/api/flags")).status_code == 401
            gone = await phone.request("DELETE", "/api/workspace", headers=ORIGIN, json=EVERYTHING)
            assert gone.status_code == 200
        assert told not in await sent_away(leaver) and told in await sent_away(reader)
        # Weeks later neither side knows the session any more, so this stands there for everyone.
        assert "A sign-in ends by itself after a while. Nothing is deleted when it does." in await sent_away(web)


async def test_after_deleting_everything_the_sign_in_page_says_once_what_remains(hosted):  # noqa: F811
    web, store, _, _ = hosted
    told = ("Your records are deleted. Your sign-in, your access dates and the date of the deletion are still here."
            " Backup copies can hold the records for a few weeks more.")
    async with at_the_desk(web, store) as reader, second_browser(web) as phone:
        refused = await reader.request("DELETE", "/api/workspace", headers=ORIGIN, json={"confirm": "delete"})
        assert refused.status_code == 422 and "set-cookie" not in refused.headers
        assert (await reader.request("DELETE", "/api/workspace", headers=ORIGIN, json=EVERYTHING)).status_code == 200
        assert (await reader.get("/")).headers["location"] == "/login"
        assert told in (await reader.get("/login")).text
        for browser in (reader, phone):                                        # The next person at this computer is not told.
            assert "Your records are" not in (await browser.get("/login")).text
        assert COOKIE not in reader.cookies
        assert (await reader.post("/login", data={"handle": "reader", "passphrase": PASSPHRASE}, headers=ORIGIN)).status_code == 303
