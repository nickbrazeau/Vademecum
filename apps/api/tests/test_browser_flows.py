"""Real Chrome workflows against an isolated app; no live model or PubMed calls.

Each desktop/narrow case starts an empty temporary database, uploads its own
source through the UI, builds cited points, compiles a page and writes a podcast.
Only the assistant, public-literature and voice-availability seams are doubled. Browser
traffic to any non-test origin is refused and recorded. This is Chrome at a
390px viewport, not a claim of on-device iPhone/Safari verification.

Build apps/web before running. Missing Chrome/Playwright or stale/missing dist
fails this suite explicitly rather than silently skipping its primary flows.
"""

from __future__ import annotations

import re
import socket
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from conftest import refusing_factory
from fake_model import FakeArticle, FakeProvider, ScriptedTurns, TurnResult
from vademecum.app import create_app
from vademecum.config import Settings, find_repo_root
from vademecum.model import podcasts, schemas
from vademecum.tenancy import Workspaces

REPO_ROOT = find_repo_root()
TOPIC = "retrieval practice"
QUOTE = (
    "Retrieval practice strengthens recall when learners attempt an answer "
    "before seeing feedback"
)
LECTURE = f"Synthetic browser-test lecture.\n\n{QUOTE}.\n"
ABSTRACT = (
    "Synthetic browser fixture, not medical guidance. "
    f"{QUOTE}. This controlled example exercises citation matching and the "
    "learning workflow without retrieving or publishing actual clinical content."
)
SECOND_QUOTE = "Spaced review revisits a topic after an interval"
LECTURE += f"{SECOND_QUOTE}.\n"
ABSTRACT += f" {SECOND_QUOTE}."
PAGE_TITLE = "Retrieval practice and spaced review"
PODCAST_TITLE = "Practising retrieval over time"
SYNTHESIS = {
    "points": [
        {
            "claim": "Attempting recall before feedback is the sequence in this example.",
            "detail": "Synthetic browser-test learning point.",
            "topics": [TOPIC],
            "citations": [{"excerpt_id": "E1", "quote": QUOTE}],
            "unclear": False,
            "questions": [],
        },
        {
            "claim": "Reviewing a topic after an interval is spaced review.",
            "detail": "A second synthetic point supports the encyclopedia page.",
            "topics": [TOPIC],
            "citations": [{"excerpt_id": "E1", "quote": SECOND_QUOTE}],
            "unclear": False,
            "questions": [],
        },
    ],
    "search_topics": [TOPIC],
}
EVIDENCE = {"relation": "supports", "quote": QUOTE, "reasoning": "In the synthetic abstract."}
ENTRY = {
    "title": PAGE_TITLE,
    "summary": "Attempt retrieval, then use feedback and review after an interval.",
    "specialty": "",
    "sections": [{"heading": "A repeatable learning sequence", "paragraphs": [
        {"text": "Attempting an answer before feedback exercises retrieval.", "points": ["p1", "p2"], "records": []},
        {"text": "Spaced review returns to a topic after an interval.", "points": ["p1", "p2"], "records": []},
    ]}],
}
PODCAST = {
    "title": PODCAST_TITLE,
    "lines": [
        {"speaker": "A", "text": "Begin by trying to recall the answer before looking at feedback."},
        {"speaker": "B", "text": "Then revisit the topic after an interval to practise retrieval again."},
    ],
    "takeaways": ["Attempt retrieval before feedback, and return after an interval."],
    "pronunciations": [],
}


class LiteTurns(ScriptedTurns):
    """Script only the model exchanges the lite user can request."""

    def __init__(self) -> None:
        super().__init__(synthesis=[SYNTHESIS], evidence=[EVIDENCE])

    async def run(self, **kwargs) -> TurnResult:
        schema = kwargs["output_schema"]
        for expected, kind, payload in (
            (schemas.ENTRY_SCHEMA, "entry", ENTRY),
            (schemas.PODCAST_SCHEMA, "podcast", PODCAST),
        ):
            if schema is expected:
                self.calls.append({"kind": kind, "prompt": kwargs["prompt"]})
                return TurnResult(payload=payload)
        return await super().run(**kwargs)


@dataclass
class ServedApp:
    base: str
    turns: LiteTurns
    provider: FakeProvider
    data_dir: Path

    def rows(self, query: str) -> list[sqlite3.Row]:
        # Read-only verification of the test DB, never a seeding shortcut.
        uri = (self.data_dir / "vademecum.sqlite3").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            return connection.execute(query).fetchall()


@pytest.fixture(scope="module")
def browser():
    assert REPO_ROOT is not None, "Vademecum repository root could not be found"
    web = REPO_ROOT / "apps" / "web"
    index = web / "dist" / "index.html"
    assert index.is_file(), "Run npm run build in apps/web before browser tests"
    inputs = [path for path in (web / "src").rglob("*")
              if ".test." not in path.name and ".spec." not in path.name
              and "__tests__" not in path.parts and "test" not in path.parts]
    inputs += list((web / "public").rglob("*"))
    inputs += [web / name for name in (
        "index.html", "package.json", "package-lock.json", "vite.config.ts",
        "tsconfig.json", "tsconfig.app.json",
    )]
    latest_input = max(path.stat().st_mtime_ns for path in inputs if path.is_file())
    assert index.stat().st_mtime_ns >= latest_input, (
        "The built frontend is stale; run npm run build before browser tests"
    )
    with sync_playwright() as driver:
        instance = driver.chromium.launch(channel="chrome", headless=True)
        yield instance
        instance.close()


@pytest.fixture()
def served(tmp_path, monkeypatch):
    import uvicorn

    # Bind once and pass this socket to uvicorn, avoiding a port-selection race.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    data_dir = tmp_path / "browser-data"
    settings = Settings(
        data_dir=data_dir, host="127.0.0.1", port=port, web_port=port,
        literature_enabled=True,
    )
    turns = LiteTurns()
    # The owner runner is shared by source builds, compile closures and podcasts.
    # Install it as services open, before any background task can capture a runner.
    open_workspace = Workspaces.get

    async def scripted_workspace(self, learner_id):
        workspace = await open_workspace(self, learner_id)
        workspace.turn_factory = turns
        workspace.build_service._turn_factory = turns
        return workspace

    monkeypatch.setattr(Workspaces, "get", scripted_workspace)
    # This suite verifies the script, not OS audio. Never enumerate or launch voices.
    monkeypatch.setattr(podcasts, "available_voices", lambda *_: [])
    provider = FakeProvider(articles=[
        FakeArticle(pmid="30012345", title="Synthetic retrieval-practice example", abstract=ABSTRACT)
    ])
    app = create_app(
        settings, transport_factory=refusing_factory(), provider_factory=lambda: provider,
    )
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning",
    ))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"{base}/api/health", timeout=0.5) as reply:
                    if reply.status == 200:
                        break
            except (urllib.error.URLError, OSError):
                time.sleep(0.05)
        else:
            pytest.fail("The isolated browser-test server did not answer /api/health")
        app.state.turn_factory = turns
        app.state.build_service._turn_factory = turns
        owner = Path.home() / "Library" / "Application Support" / "Vademecum"
        assert owner != data_dir and owner not in data_dir.parents
        assert app.state.database_path == data_dir / "vademecum.sqlite3"
        yield ServedApp(base, turns, provider, data_dir)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        assert not thread.is_alive(), "The isolated browser-test server failed to stop"


@pytest.fixture(params=[(1280, 900), (390, 844)], ids=["desktop-chrome", "390px-chrome"])
def page(browser, served, request):
    width, height = request.param
    context = browser.new_context(viewport={"width": width, "height": height})
    blocked: list[str] = []
    errors: list[str] = []

    def local_only(route):
        if route.request.url.startswith(served.base + "/"):
            route.continue_()
        else:
            blocked.append(route.request.url)
            route.abort()

    context.route("**/*", local_only)
    tab = context.new_page()
    tab.set_default_timeout(15_000)
    tab.on("pageerror", lambda error: errors.append(str(error)))
    try:
        yield tab
        assert blocked == [], f"The browser attempted external requests: {blocked}"
        assert errors == [], f"Uncaught browser errors: {errors}"
    finally:
        context.close()


def _no_overflow(page) -> None:
    overflow = page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert overflow <= 1, f"The layout scrolls sideways by {overflow}px"


def _api_read(page, path: str):
    return page.evaluate(
        "async path => { const r = await fetch(path, {cache:'no-store'}); "
        "if (!r.ok) throw new Error('read failed ' + r.status); return r.json(); }", path,
    )


def _response(page, path: str):
    return page.expect_response(lambda response: response.url.endswith(path)
                                and response.request.method == "POST")


def _wait_for(page, read, condition, *, timeout=15_000):
    """Poll real API state while allowing browser event handlers to run."""
    deadline = time.monotonic() + timeout / 1000
    latest = None
    while time.monotonic() < deadline:
        latest = read()
        if condition(latest):
            return latest
        page.wait_for_timeout(50)
    pytest.fail(f"The isolated workflow did not finish: {latest}")


def test_upload_build_compile_and_podcast_are_real_browser_flows(served, page):
    page.goto(served.base + "/foundation", wait_until="networkidle")
    page.get_by_label("Title", exact=True).fill("Browser source pile")
    page.get_by_role("button", name="Create pile", exact=True).click()
    pile = page.get_by_role("button", name=re.compile(r"^Browser source pile"))
    expect(pile).to_be_visible()
    pile.click()
    page.get_by_label("Add files", exact=True).set_input_files({
        "name": "study-lecture.txt", "mimeType": "text/plain", "buffer": LECTURE.encode(),
    })
    with page.expect_response(lambda reply: reply.request.method == "POST"
                              and reply.url.endswith("/sources")) as uploaded:
        page.get_by_role("button", name="Add file", exact=True).click()
    assert uploaded.value.status == 201
    upload = uploaded.value.json()
    assert upload["accepted"] == 1 and upload["rejected"] == 0
    source = upload["results"][0]["source"]
    assert source["status"] == "extracted"
    assert source["char_count"] == len(LECTURE.strip())
    expect(page.locator(".source").get_by_text("study-lecture.txt", exact=True)).to_be_visible()
    expect(pile.locator(".row-meta")).to_contain_text("1 files · 0 notes · 0 points")
    assert "questions" not in pile.inner_text()
    assert served.turns.calls == [] and served.provider.queries == []

    # Only the second explicit action sends the exact source excerpts.
    page.get_by_role("button", name="Build learning material", exact=True).click()
    send = page.get_by_role("button", name="Send this batch to the model", exact=True)
    expect(send).to_be_enabled()
    expect(page.locator(".excerpts")).to_contain_text(QUOTE)
    expect(page.locator(".excerpts")).to_contain_text(SECOND_QUOTE)
    expect(page.locator(".excerpts")).to_contain_text("study-lecture.txt")
    expect(page.locator(".build")).to_contain_text("OpenAI")
    assert served.turns.calls == [] and served.provider.queries == []
    _no_overflow(page)
    send.click()
    expect(page.locator(".run-report")).to_contain_text("Finished", timeout=30_000)
    expect(page.locator(".run-report")).to_contain_text("2 learning points")
    expect(pile.locator(".row-meta")).to_contain_text("2 points")
    expect(pile.locator(".row-meta")).to_contain_text("fully processed")
    assert [call["kind"] for call in served.turns.calls] == ["synthesis", "evidence", "evidence"]
    assert served.provider.queries and all(len(query) < 100 for query in served.provider.queries)
    assert len(served.rows("SELECT id FROM learning_points")) == 2
    for table in ("tutor_questions", "board_questions", "flashcards"):
        assert served.rows(f"SELECT id FROM {table}") == [], table
    _no_overflow(page)
    page.screenshot(path=str(served.data_dir.parent / "sources-built.png"), full_page=True)

    # Compile through the visible Foundation action, then read the cited result.
    with _response(page, "/api/encyclopedia/compile") as compiled:
        page.get_by_role("button", name="Compile now", exact=True).click()
    assert compiled.value.status == 202
    listing = _wait_for(page, lambda: _api_read(page, "/api/encyclopedia"),
                        lambda state: state["counts"]["entries"] == 1 and not state["running"])
    entry = listing["entries"][0]
    assert entry["title"] == PAGE_TITLE
    assert listing["last_refresh"]["pages"]["compiled"] == 1
    page.get_by_role("navigation", name="Sections").get_by_text("Encyclopedia", exact=True).click()
    page.get_by_role("link", name=PAGE_TITLE, exact=True).click()
    article = page.locator(".encyclopedia-page")
    expect(article.get_by_role("heading", name=PAGE_TITLE, exact=True)).to_be_visible()
    expect(article).to_contain_text("Compiled from 2 learning points")
    expect(article.locator(".page-sources").first).to_contain_text("study-lecture.txt")
    expect(article).to_contain_text(ENTRY["sections"][0]["paragraphs"][0]["text"])
    assert "entry" in [call["kind"] for call in served.turns.calls]
    _no_overflow(page)
    page.screenshot(path=str(served.data_dir.parent / "encyclopedia-page.png"), full_page=True)

    page.get_by_role("navigation", name="Sections").get_by_text("Podcast", exact=True).click()
    page.get_by_text("Or write one from chosen pages", exact=True).click()
    page.get_by_role("radio", name="Pages I choose (up to six)", exact=True).check()
    page.get_by_role("checkbox", name=PAGE_TITLE, exact=True).check()
    with _response(page, "/api/podcasts") as created:
        page.get_by_role("button", name="Write an episode", exact=True).click()
    assert created.value.status == 202
    episode_id = created.value.json()["id"]
    episode = _wait_for(page, lambda: _api_read(page, f"/api/podcasts/{episode_id}"),
                        lambda value: value["status"] in {"scripted", "failed"})
    assert episode["status"] == "scripted", episode
    assert episode["entry_ids"] == [entry["id"]]
    assert episode["title"] == PODCAST_TITLE
    assert episode["script"] == PODCAST["lines"]
    assert any(item.get("entry_id") == entry["id"] for item in episode["sources"])
    page.reload(wait_until="networkidle")
    card = page.locator(".podcast-episode").filter(has_text=PODCAST_TITLE)
    expect(card).to_contain_text("script ready")
    card.get_by_text(re.compile(r"^The script ")).click()
    expect(card).to_contain_text(PODCAST["lines"][0]["text"])
    assert served.turns.prompts("podcast")
    for table in ("tutor_questions", "board_questions", "flashcards"):
        assert served.rows(f"SELECT id FROM {table}") == [], table
    assert not any(call["kind"] in {"assessment", "grading", "board", "flashcards", "socratic"}
                   for call in served.turns.calls)
    _no_overflow(page)
    page.screenshot(path=str(served.data_dir.parent / "podcast-script.png"), full_page=True)


def test_shell_alias_and_private_storage_policy(served, page):
    page.goto(served.base + "/piles", wait_until="networkidle")
    expect(page.get_by_role("heading", name="An empty pile", exact=True)).to_be_visible()
    navigation = page.get_by_role("navigation", name="Sections")
    for label in ("Today", "Encyclopedia", "Podcast", "Notes", "Foundation", "Settings"):
        expect(navigation.get_by_text(label, exact=True)).to_be_visible()
    for label in ("Tutor", "Flashcards", "Improvement Map", "Experimental"):
        expect(navigation.get_by_text(label, exact=True)).to_have_count(0)
    expect(page.get_by_role("contentinfo")).to_contain_text("not a substitute for clinical judgment")
    _no_overflow(page)
    health = _api_read(page, "/api/health")
    assert health["status"] == "ok" and health["loopback_only"] is True
    retired = page.evaluate("""async () => Promise.all(
        ['/api/tutor', '/api/tutor/board/next', '/api/flashcards', '/api/socratic', '/api/learner']
        .map(async path => (await fetch(path, {cache:'no-store'})).status)
    )""")
    assert retired == [404] * 5
    cache_control = page.evaluate(
        "async () => (await fetch('/api/today', {cache:'no-store'})).headers.get('cache-control')"
    )
    assert "no-store" in cache_control
    keys = page.evaluate("() => Object.keys(localStorage)")
    assert all(key.startswith("vademecum.draft.") for key in keys)
    cached_api = page.evaluate("""async () => {
        const found = [];
        for (const name of await caches.keys()) {
            for (const req of await (await caches.open(name)).keys()) {
                if (new URL(req.url).pathname.startsWith('/api')) found.push(req.url);
            }
        }
        return found;
    }""")
    assert cached_api == []
    assert served.turns.calls == [] and served.provider.queries == []
