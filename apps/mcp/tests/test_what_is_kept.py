"""The page about what is kept: anyone may read it, and the sign-in and consent pages point to it."""

import html
import logging
import re
import time
from contextlib import aclosing, asynccontextmanager, closing

import httpx
import pytest
from vademecum_mcp.api_client import ApiClient
from vademecum_mcp.auth import pages
from vademecum_mcp.auth.store import AccessStore
from vademecum_mcp.config import McpSettings
from vademecum_mcp.server import build_http_app

from tests.mcp_support import API_ORIGIN, MCP_ORIGIN, PASSPHRASE
from tests.test_mcp_auth import pkce, register, start_authorization
from tests.test_mcp_desk import dist, gateway, sign_up  # noqa: F401 - fixtures
from tests.test_pilot_gateway import ORIGIN, enroll, hosted, open_view  # noqa: F401 - a fixture

pytestmark = pytest.mark.anyio


@asynccontextmanager
async def signed_out(folder, dist, **changes):  # noqa: F811
    """A browser nobody has signed in with, at a hosted gateway with these settings."""
    settings = McpSettings(data_dir=folder / "pilot", mcp_public_url=MCP_ORIGIN, tenancy="multi", pilot_enabled=True,
                           mcp_desk_dist=dist, **changes)
    settings.prepare()
    with closing(AccessStore(settings.access_db_path)) as store:
        app = build_http_app(settings, ApiClient(API_ORIGIN, timeout=5), store)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=MCP_ORIGIN) as web:
            yield web


async def consent(web):
    client = await register(web)
    return await web.get("/consent", params={"request": await start_authorization(web, client["client_id"], pkce()[1])})


async def sign_in_pages(web):
    """The sign-in page and the consent page, as they open and after a wrong passphrase."""
    fresh = [await web.get("/login"), await consent(web)]
    wrong = {"request": re.search('name="request" value="(.*?)"', fresh[1].text)[1], "handle": "reader", "passphrase": "a wrong one"}
    refused = [await web.post(address, data=wrong, headers=ORIGIN) for address in ("/login", "/consent")]
    assert all("That handle and passphrase do not match." in page.text for page in refused)
    return *fresh, *refused


def words(page):
    return " ".join(html.unescape(re.sub("<[^>]+>", " ", page.text.partition("<main>")[2])).split())


async def test_anyone_may_read_what_is_kept_before_signing_in(tmp_path, dist):  # noqa: F811
    async with signed_out(tmp_path, dist) as web:
        assert (await web.get("/anything-else")).headers["location"] == "/login"
        page = await web.get("/what-is-kept")
        assert page.status_code == 200 and page.headers["content-security-policy"].startswith("default-src 'none'")
    told = words(page)
    for fact in (
        "Your handle, your access dates and the assistants you connected. Also when you joined, when you last signed in, and when"
        " you connected each assistant or chose a new passphrase.",
        "Your passphrase is kept only in a scrambled form that nobody can read.",
        "What you write or build here, with the dates: questions, goals, exam scores, report lines, learning notes, study bundles"
        " and your settings.",
        "For about a month the server also keeps when you signed in, when your assistants used it, and a log of requests that"
        " holds neither your handle nor your words.",
        "You, and the assistants you connect. No page shows any of it to your program director.",
        "sees a note about that text, without your name, question or notes. That note stays after you delete your records.",
        "The person who runs this server, who may be your director, sees your handle, dates and last sign-in, and could open the stored files.",
        "becomes part of your conversation with it, under the terms of your own account",
        "Names or other details of patients. Vademecum is for general learning, not for the care of a patient.",
        "You can download or delete your records on the desk, also after your access has ended, but not while it is paused.",
        "When you delete them, the server notes only the date and time.",
        "To have your sign-in removed, ask the person who invited you. About a month after that, only a random number is left here,"
        " with your access dates and the time of the removal.",
    ):
        assert fact in told, fact
    # It states facts. Nothing in it may sound like the institution's approval.
    assert not re.search("approve|verif|complian|HIPAA|secure|Terms|Questions", told) and not re.search("[—!]", told)


def test_when_someone_signed_in_is_kept_for_about_a_month(tmp_path, monkeypatch):
    """An assistant's sign-in is renewed about every hour of use. Each time is kept with the account until the sign-in would have ended."""
    settings, began = McpSettings(), time.time()
    with closing(AccessStore(tmp_path / "access.sqlite3")) as store:
        for day in range(60):
            monkeypatch.setattr("vademecum_mcp.auth.store.time.time", lambda now=began + day * 86400: now)
            store.issue_tokens(client_id="assistant", scopes=["vademecum"], resource=None, learner_id="lrn_reader",
                               access_ttl=settings.mcp_access_token_ttl, refresh_ttl=settings.mcp_refresh_token_ttl)
        days, = store._conn.execute("SELECT count(*) FROM tokens WHERE kind = 'refresh'").fetchone()  # noqa: SLF001
    assert 28 <= days <= 32


def test_when_someone_joined_and_chose_a_new_passphrase_stays_longer(tmp_path, monkeypatch):
    """So the page has to name these times. Only by them does a restored copy know which passphrase was chosen last."""
    with closing(AccessStore(tmp_path / "access.sqlite3")) as store:
        for known in (None, "reader"):
            store.redeem_invite(code=store.create_invite(handle=known), handle="reader", passphrase=PASSPHRASE)
        monkeypatch.setattr("vademecum_mcp.auth.store.time.time", lambda now=time.time() + 60 * 86400: now)
        store.create_invite()                        # Making one clears the codes that ran out.
        kept, = store._conn.execute("SELECT count(used_at) FROM invites").fetchone()  # noqa: SLF001
    assert kept == 2


async def test_the_log_holds_the_number_of_a_question_but_no_handle_and_no_word(hosted, caplog):  # noqa: F811
    web, store, *_ = hosted
    with caplog.at_level(logging.DEBUG):
        async with aclosing(await sign_up(web, store, "zorvexa")) as reader:
            enroll("zorvexa")
            await open_view(reader)
            asked = await reader.post("/api/flags", headers=ORIGIN, json={"text": "What is quillmark?", "topic": "Fernhollow"})
            address = "/api/flags/" + asked.json()["id"]
            assert (await reader.delete(address, headers=ORIGIN)).status_code == 204
    assert f"method=DELETE path={address} status=204" in caplog.text
    assert not re.search("zorvexa|quillmark|fernhollow", caplog.text, re.IGNORECASE)


async def test_it_names_practice_questions_only_where_they_are_turned_on(tmp_path, dist):  # noqa: F811
    told = []
    for turned_on in (False, True):
        async with signed_out(tmp_path / str(turned_on), dist, questions_enabled=turned_on) as web:
            told.append(words(await web.get("/what-is-kept")))
            asked = "build study bundles and practice questions, change" if turned_on else "build study bundles, change"
            assert asked in words(await consent(web))
    off, on = told
    for added in (", answers to practice questions", " They cannot read your answers to practice questions."):
        assert added not in off and on.count(added) == 1
        on = on.replace(added, "")
    assert on == off


async def test_the_sign_in_and_consent_pages_point_to_it(tmp_path, dist):  # noqa: F811
    async with signed_out(tmp_path, dist) as web:
        for page in await sign_in_pages(web):
            assert page.status_code == 200
            _, signing_in, joining = page.text.split("<form ")
            joining, _, foot = joining.partition("</form>")
            assert 'it is worth reading <a href="/what-is-kept"' in joining and "what-is-kept" not in signing_in
            assert '<a href="/what-is-kept"' in foot
            assert "Questions?" not in page.text and "Terms" not in page.text      # Nobody has set them.


async def test_the_contact_and_the_terms_stand_on_all_of_them_once_set(tmp_path, dist):  # noqa: F811
    async with signed_out(tmp_path, dist, support_contact=" help@example.org ", terms_url="https://example.org/terms?a=1&b=2") as web:
        kept = await web.get("/what-is-kept")
        assert "To have your sign-in removed, ask help@example.org ." in words(kept) and "who invited you" not in kept.text
        for page in (kept, *await sign_in_pages(web)):
            assert '<a href="mailto:help@example.org">help@example.org</a>' in page.text
            assert '<a href="https://example.org/terms?a=1&amp;b=2" target="_blank">Terms</a>' in page.text


@pytest.mark.parametrize("contact, address", [
    ("help@example.org", "mailto:help@example.org"), ("https://example.org/help", "https://example.org/help"),
    ("(919) 555-0100", "tel:9195550100"), ("+1 919 555 0100", "tel:+19195550100"),
    ("The chief residents, room 4", None), ("http://example.org/help", None), ("javascript:alert(1)", None),
    ("help@example.org?bcc=other@example.org", None), ('https://example.org/" onclick="alert(1)', None),
    ("<script>alert(1)</script>", None),
])
def test_a_contact_is_a_link_only_where_that_is_safe(contact, address):
    shown = pages.contact_link(contact)
    assert re.findall('href="(.*?)"', shown) == ([address] if address else [])
    assert html.unescape(re.sub("^<a .*?>|</a>$", "", shown)) == contact
    assert "<script" not in shown and '" ' not in shown


@pytest.mark.parametrize("terms", ["", "example.org/terms", "http://example.org/terms", "javascript:alert(1)", 'https://example.org/"><script>'])
def test_terms_at_any_other_address_are_ignored(terms):
    assert pages.terms_link(terms) == "" and "Terms" not in pages.about("", terms)


async def test_a_personal_copy_has_no_such_page(gateway):  # noqa: F811
    web, _ = gateway
    assert (await web.get("/what-is-kept")).headers["location"] == "/login"
    for page in (await web.get("/login"), await consent(web)):
        assert page.status_code == 200 and "what-is-kept" not in page.text
