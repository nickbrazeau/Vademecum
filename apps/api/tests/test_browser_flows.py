"""Real Chrome workflows against an isolated app; no live model or PubMed calls.

Each desktop/narrow case starts an empty temporary database, uploads its own
source through the UI and genuinely builds, reveals, grades and advances. The
only doubles are the model turn runner and public-literature provider. Browser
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
from fake_model import FakeArticle, FakeProvider, ScriptedTurns
from vademecum.app import create_app
from vademecum.appserver.errors import BridgeTimeout
from vademecum.config import Settings, find_repo_root

REPO_ROOT = find_repo_root()
AXE = REPO_ROOT / "apps/web/node_modules/axe-core/axe.min.js"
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
QUESTION_PROMPTS = (
    "What sequence does this synthetic lecture describe for retrieval practice?",
    "When should feedback be shown in the synthetic retrieval-practice example?",
)
SYNTHESIS = {
    "points": [{
        "claim": "Attempting recall before feedback is the sequence in this example.",
        "detail": "Synthetic browser-test learning point.",
        "topics": [TOPIC],
        "citations": [{"excerpt_id": "E1", "quote": QUOTE}],
        "unclear": False,
        "questions": [{
            "prompt": prompt,
            "reference_answer": "Attempt an answer before seeing feedback.",
            "rubric": "Names both the attempt and the subsequent feedback.",
            "citations": [{"excerpt_id": "E1", "quote": QUOTE}],
        } for prompt in QUESTION_PROMPTS],
    }],
    "search_topics": [TOPIC],
}
EVIDENCE = {"relation": "supports", "quote": QUOTE, "reasoning": "In the synthetic abstract."}
ASSESSMENT = {"verdict": "sound", "problems": [], "notes": "Synthetic assessment."}
GRADE = {
    "outcome": "correct",
    "feedback": "You put the attempt before the feedback.",
    "strengths": "Both steps are in the expected order.",
    "missing_or_unsafe": "",
    "improved_answer": "Attempt an answer before seeing feedback.",
    "uncertainty": "Synthetic browser fixture only.",
}


@dataclass
class ServedApp:
    base: str
    turns: ScriptedTurns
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
        # Playwright's routes do not see where a redirect leads. With no name to look up, no test leaves this computer.
        instance = driver.chromium.launch(
            channel="chrome", headless=True, args=["--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"],
        )
        yield instance
        instance.close()


@pytest.fixture()
def served(tmp_path):
    import uvicorn

    # Bind once and pass this socket to uvicorn, avoiding a port-selection race.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    data_dir = tmp_path / "browser-data"
    settings = Settings(
        data_dir=data_dir, host="127.0.0.1", port=port, web_port=port,
        literature_enabled=True, sources_dir=tmp_path / "personal-sources", cases_enabled=False,
    )
    turns = ScriptedTurns(
        synthesis=[SYNTHESIS], evidence=[EVIDENCE], assessment=[ASSESSMENT]
    )
    turns.grading = [GRADE]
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


def _usable(page) -> None:
    """Fits the window, and axe-core finds nothing that shuts out a screen reader, a keyboard or weak eyes."""
    _no_overflow(page)
    page.evaluate(AXE.read_text(encoding="utf-8"))
    faults = page.evaluate("axe.run(document, {resultTypes: ['violations']})")["violations"]
    assert not faults, [(fault["id"], [node["html"][:120] for node in fault["nodes"]]) for fault in faults]


def _cut_words(page) -> list[str]:
    """Words of the navigation with a line break inside, on the smallest phone and with text at twice its size."""
    window, cut = page.viewport_size, []
    for width, size in ((320, "100%"), (390, "200%")):
        page.set_viewport_size({"width": width, "height": window["height"]})
        page.evaluate("size => { document.documentElement.style.fontSize = size }", size)
        cut += page.locator("nav").locator("a, button").evaluate_all("""links => links.flatMap(link => {
            const text = link.firstChild, range = document.createRange();
            let at = 0;
            return text.data.split(' ').filter(word => {
                range.setStart(text, at);
                range.setEnd(text, at + word.length);
                at += word.length + 1;
                return new Set([...range.getClientRects()].map(box => box.top)).size > 1;
            });
        })""")
    page.set_viewport_size(window)
    page.evaluate("() => { document.documentElement.style.fontSize = '' }")
    return cut


def _api_read(page, path: str):
    return page.evaluate(
        "async path => { const r = await fetch(path, {cache:'no-store'}); "
        "if (!r.ok) throw new Error('read failed ' + r.status); return r.json(); }", path,
    )


def _response(page, path: str):
    return page.expect_response(lambda response: response.url.endswith(path)
                                and response.request.method == "POST")


def test_upload_build_tutor_and_literature_are_real_browser_flows(served, page):
    page.goto(served.base + "/sources", wait_until="networkidle")
    page.get_by_label("Title", exact=True).fill("Browser study pile")
    page.get_by_role("button", name="Create pile", exact=True).click()
    pile = page.get_by_role("button", name=re.compile(r"^Browser study pile"))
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
    expect(pile).to_contain_text(
        "1 files · 0 notes · 0 points · 0 questions · "
        f"0 of {len(LECTURE.strip())} extracted-text characters processed"
    )
    assert served.turns.calls == [] and served.provider.queries == []

    # Preview is genuinely read-only; only the second explicit button builds.
    page.get_by_role("button", name="Build learning material", exact=True).click()
    send = page.get_by_role("button", name="Send this batch to the model", exact=True)
    expect(send).to_be_enabled()
    expect(page.locator(".excerpts")).to_contain_text(QUOTE)
    expect(page.locator(".excerpts")).to_contain_text("study-lecture.txt")
    expect(page.locator(".build")).to_contain_text("OpenAI")
    assert served.turns.calls == [] and served.provider.queries == []
    _no_overflow(page)
    send.click()
    expect(page.locator(".run-report")).to_contain_text("Finished", timeout=30_000)
    expect(page.locator(".run-report")).to_contain_text("2 questions")
    expect(pile).to_contain_text(
        "1 files · 0 notes · 1 points · 2 questions · fully processed"
    )
    assert [call["kind"] for call in served.turns.calls] == [
        "synthesis", "evidence", "assessment", "assessment",
    ]
    assert served.provider.queries == [f'"{TOPIC}"']
    assert len(served.rows("SELECT id FROM tutor_questions")) == 2
    page.screenshot(path=str(served.data_dir.parent / "sources-built.png"), full_page=True)

    page.get_by_role("navigation", name="Sections").get_by_text("Tutor", exact=True).click()
    questions = page.get_by_role("button", name=re.compile("^Board questions"))
    questions.click()
    expect(page.get_by_role("heading", name="Question", exact=True)).to_be_visible()
    prompt = page.locator(".prompt")
    first = prompt.inner_text()
    assert first in QUESTION_PROMPTS
    first_state = _api_read(page, "/api/tutor/next")
    first_id = first_state["question"]["id"]
    assert first_state["cycle"]["total"] == 2
    assert "reference_answer" not in first_state["question"]
    calls_before_reveal = len(served.turns.calls)
    page.get_by_role("button", name="Show reference answer", exact=True).click()
    expect(page.get_by_role("heading", name="Reference answer", exact=True)).to_be_visible()
    assert len(served.turns.calls) == calls_before_reveal

    answer = page.get_by_role("textbox", name="Your answer", exact=True)
    answer.fill("Attempt an answer before seeing feedback.")
    with _response(page, "/api/tutor/grade") as graded:
        page.get_by_role("button", name="Grade with the model", exact=True).click()
    assert graded.value.status == 200
    assert graded.value.json()["attempt"]["graded_by"] == "model"
    expect(page.get_by_role("heading", name="Correct", exact=True)).to_be_visible()
    assert len(served.turns.prompts("grading")) == 1
    assert "Attempt an answer before seeing feedback." in served.turns.prompts("grading")[0]
    assert page.evaluate("key => localStorage.getItem(key)",
                         f"vademecum.draft.answer.{first_id}") is None
    _no_overflow(page)
    page.screenshot(path=str(served.data_dir.parent / "tutor-graded.png"), full_page=True)

    page.get_by_role("button", name="Next question", exact=True).click()
    expect(prompt).not_to_have_text(first)
    second = prompt.inner_text()
    second_state = _api_read(page, "/api/tutor/next")
    second_id = second_state["question"]["id"]
    assert second in QUESTION_PROMPTS and second_id != first_id
    assert second_state["cycle"]["cycle_number"] == first_state["cycle"]["cycle_number"]
    draft = "I am working through the order of the steps."
    answer.fill(draft)
    page.reload(wait_until="networkidle")
    questions.click()
    expect(page.locator(".prompt")).to_have_text(second)
    expect(answer).to_have_value(draft)
    assert _api_read(page, "/api/tutor/next")["question"]["id"] == second_id

    # HTTP 200 with attempt:null is a refusal, not a successful grade.
    refused_answer = "My patient needs a decision; what should I do for them?"
    answer.fill(refused_answer)
    with _response(page, "/api/tutor/grade") as refusal:
        page.get_by_role("button", name="Grade with the model", exact=True).click()
    refused = refusal.value.json()
    assert refusal.value.status == 200 and refused["attempt"] is None
    assert refused["refused"] == "patient_specific"
    expect(page.get_by_role("alert")).to_contain_text("specific patient")
    expect(answer).to_have_value(refused_answer)
    assert len(served.turns.prompts("grading")) == 1
    assert len(_api_read(page, "/api/tutor/history")) == 1
    page.reload(wait_until="networkidle")
    questions.click()
    expect(answer).to_have_value(refused_answer)

    # A dispatched timeout must retain the draft and offer labelled self-assessment.
    served.turns.grading = [BridgeTimeout()]
    answer.fill(draft)
    with _response(page, "/api/tutor/grade") as unavailable:
        page.get_by_role("button", name="Grade with the model", exact=True).click()
    assert unavailable.value.status == 503
    expect(page.get_by_role("heading", name="Judge it yourself instead")).to_be_visible()
    expect(page.get_by_role("heading", name="Reference answer", exact=True)).to_be_visible()
    expect(answer).to_have_value(draft)
    assert len(_api_read(page, "/api/tutor/history")) == 1
    _no_overflow(page)
    with _response(page, "/api/tutor/self-assess") as self_assessed:
        page.get_by_role("button", name="Partly", exact=True).click()
    recorded = self_assessed.value.json()["attempt"]
    assert recorded["graded_by"] == "self" and recorded["outcome"] == "self_assessed"
    expect(page.locator(".attempt-self")).to_contain_text("the model did not grade it")
    assert len(_api_read(page, "/api/tutor/history")) == 2
    page.get_by_role("button", name="Next question", exact=True).click()
    expect(page.locator(".prompt")).not_to_have_text(second)
    next_cycle = _api_read(page, "/api/tutor/next")
    assert next_cycle["cycle"]["cycle_number"] == first_state["cycle"]["cycle_number"] + 1
    assert next_cycle["question"]["id"] == first_id
    page.reload(wait_until="networkidle")
    questions.click()
    expect(page.locator(".prompt")).to_have_text(first)

    # A watch is separately opted into; a manual check works while weekly is off.
    nav = page.get_by_role("navigation", name="Sections")
    nav.get_by_text("Settings", exact=True).click()
    literature = page.locator("#literature-settings")
    expect(literature).to_be_visible()
    weekly = literature.get_by_role("switch", name="Check weekly while Vademecum is running")
    expect(weekly).not_to_be_checked()
    assert _api_read(page, "/api/literature/settings")["weekly_enabled"] is False
    literature.get_by_text("Suggested watch topics", exact=True).click()
    suggested = literature.get_by_role("table", name="Suggested topics")
    expect(suggested).to_contain_text(f'"{TOPIC}"')
    with _response(page, "/api/literature/topics") as added_topic:
        suggested.get_by_role("switch", name=f"Watch {TOPIC}", exact=True).click()
    assert added_topic.value.status == 201
    assert added_topic.value.json()["query"] == f'"{TOPIC}"'
    assert _api_read(page, "/api/literature/settings")["weekly_enabled"] is False
    previous_queries = len(served.provider.queries)
    with _response(page, "/api/literature/check") as checked:
        literature.get_by_role("button", name="Check for new literature now", exact=True).click()
    check_report = checked.value.json()
    assert checked.value.status == 200 and check_report["status"] == "ok"
    assert len(check_report["results"]) == 1
    assert check_report["results"][0]["status"] == "ok"
    assert len(served.provider.queries) == previous_queries + 1
    assert served.provider.queries[0] == f'"{TOPIC}"'
    assert all(query == f'"{TOPIC}"' for query in served.provider.queries[1:])
    expect(weekly).not_to_be_checked()
    nav.get_by_text("Today", exact=True).click()
    page.get_by_text("New in the literature", exact=True).click()
    expect(page.locator(".update").first).to_contain_text(TOPIC)
    expect(page.locator(".update").first.get_by_role("link")).to_have_attribute(
        "href", "https://pubmed.ncbi.nlm.nih.gov/30012345/",
    )
    nav.get_by_text("Settings", exact=True).click()
    with page.expect_response(lambda reply: reply.url.endswith("/literature/settings")
                              and reply.request.method == "PUT") as enabled:
        weekly.click()
    assert enabled.value.json()["weekly_enabled"] is True
    assert enabled.value.json()["running"] is True
    expect(weekly).to_be_checked()
    page.reload(wait_until="networkidle")
    expect(weekly).to_be_checked()
    with page.expect_response(lambda reply: reply.url.endswith("/literature/settings")
                              and reply.request.method == "PUT") as disabled:
        weekly.click()
    assert disabled.value.json()["weekly_enabled"] is False
    assert disabled.value.json()["running"] is False
    expect(weekly).not_to_be_checked()
    _no_overflow(page)
    assert len(served.turns.prompts("grading")) == 2
    assert len(served.rows("SELECT id FROM sources")) == 1


def test_shell_alias_and_private_storage_policy(served, page):
    page.goto(served.base + "/piles", wait_until="networkidle")
    expect(page.get_by_role("heading", name="An empty pile", exact=True)).to_be_visible()
    navigation = page.get_by_role("navigation", name="Sections")
    expect(navigation.get_by_role("link")).to_have_text([
        "Today", "Tutor", "Encyclopedia", "Improvement Map", "ArXive", "Podcast", "Notes", "Experimental", "Foundation", "Settings",
    ])
    expect(navigation.get_by_role("link", name="Foundation")).to_have_attribute("aria-current", "page")
    expect(page.get_by_text("Personal", exact=True)).to_be_visible()
    assert not _cut_words(page)
    expect(page.get_by_role("contentinfo")).to_contain_text("not a substitute for clinical judgment")
    _no_overflow(page)
    health = _api_read(page, "/api/health")
    assert health["status"] == "ok" and health["loopback_only"] is True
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


def test_personal_settings_keep_the_original_workspace_accessible(served, page):
    page.goto(served.base + "/settings", wait_until="networkidle")
    navigation = page.get_by_role("navigation", name="Sections")
    picker = page.get_by_role("region", name="Tabs")
    picker.get_by_role("button", name="Move Notes up", exact=True).click()
    picker.get_by_role("switch", name="Experimental", exact=True).click()
    picker.get_by_role("button", name="Save", exact=True).click()
    expect(picker.get_by_text("Saved your tabs.")).to_be_visible()
    page.reload(wait_until="networkidle")
    expect(navigation.get_by_role("link")).to_have_text([
        "Today", "Tutor", "Encyclopedia", "Improvement Map", "ArXive", "Notes", "Podcast", "Foundation", "Settings",
    ])
    _no_overflow(page)
    navigation.get_by_role("link", name="Notes", exact=True).click()
    page.get_by_role("button", name="New note", exact=True).click()
    editor = page.locator(".note-editor")
    editor.get_by_label("Title", exact=True).fill("Review example")
    editor.get_by_label("Note, in Markdown", exact=True).fill("Example for the personal notebook.")
    editor.get_by_role("button", name="Save", exact=True).click()
    expect(editor.get_by_role("button", name="Saved", exact=True)).to_be_visible()
    page.reload(wait_until="networkidle")
    expect(page.get_by_text("Review example", exact=True).first).to_be_visible()
    _no_overflow(page)
    page.get_by_role("button", name="Add source", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("New pile name").fill("Study")
    dialog.get_by_label("Paste text (optional)", exact=True).fill("A synthetic study example.")
    with _response(page, "/api/sources/folder-drop") as filed:
        dialog.get_by_role("button", name="Add", exact=True).click()
    assert filed.value.status == 201
    expect(dialog.get_by_text(re.compile(r"1 filed in piles/"))).to_be_visible()
    study = served.data_dir.parent / "personal-sources" / "piles" / "mediumconfidence" / "Study"
    assert [item.read_text().strip() for item in study.glob("*.md")] == ["A synthetic study example."]
    assert served.turns.calls == [] and served.provider.queries == []


def _put_recording(root, statement):
    """Two seconds of silence where the narrator would have left the podcast."""
    import lameenc

    encoder = lameenc.Encoder()
    encoder.set_bit_rate(64)
    encoder.set_in_sample_rate(24000)
    encoder.set_channels(1)
    for database in (root / "learners").glob("*/vademecum.sqlite3"):
        with closing(sqlite3.connect(database)) as db:
            made = db.execute("SELECT id FROM gap_bundles WHERE instr(explanation, ?)", (statement,)).fetchall()
        for (bundle,) in made:
            (database.parent / "podcasts").mkdir(exist_ok=True)
            recording = database.parent / "podcasts" / f"{bundle}.mp3"
            recording.write_bytes(bytes(encoder.encode(b"\0\0" * 48000)) + bytes(encoder.flush()))
            return
    raise AssertionError("no such bundle")


@pytest.mark.parametrize("width", [1280, 390])
def test_pilot_director_and_resident_workflow(browser, tmp_path, width):
    """Two actual browser sessions. No real credentials, content, or external requests."""
    import json

    from mcp.shared.auth import OAuthClientInformationFull
    from scripts.pilot_demo import hosted, populate
    from vademecum.db import COMMON_DATABASE_FILENAME, connect
    from vademecum.storage import membership

    errors: list[str] = []
    blocked: list[str] = []
    with hosted() as demo:
        student, faculty = populate(demo)

        def sign_in(account):
            context = browser.new_context(viewport={"width": width, "height": 900})

            def local_only(route):
                if route.request.url.startswith(demo.url + "/"):
                    route.continue_()
                else:
                    blocked.append(route.request.resource_type)
                    route.abort()

            context.route("**/*", local_only)
            tab = context.new_page()
            tab.set_default_timeout(8000)
            tab.on("pageerror", lambda error: errors.append(str(error)))
            tab.on("console", lambda line: errors.append(line.text) if "Content Security Policy" in line.text else None)
            tab.goto(demo.url + "/login")
            enter(tab, account)
            return tab

        def enter(tab, account):
            tab.get_by_label("Handle", exact=True).fill(account.handle)
            tab.get_by_label("Passphrase", exact=True).fill(account.passphrase)
            tab.get_by_role("button", name="Sign in", exact=True).click()
            expect(tab.get_by_role("navigation")).to_be_visible()

        def look_again(tab):
            tab.evaluate("() => window.dispatchEvent(new Event('focus'))")

        def button(tab, label):
            return tab.get_by_role("button", name=label, exact=True)

        resident = sign_in(student)
        director = sign_in(faculty)
        try:
            nav = resident.get_by_role("navigation")
            expect(nav.get_by_role("link")).to_have_text(["Today", "Tutor", "Improvement Map", "ArXive", "Settings"])
            expect(nav).not_to_contain_text("Sources")
            expect(director.get_by_role("navigation")).to_contain_text("Sources")
            expect(button(director, "Flag a gap")).to_have_count(0)
            expect(resident.get_by_text("Prepare for journal club", exact=True)).to_be_visible()
            expect(resident.get_by_text("Study bundle requested", exact=True)).to_have_count(2)
            expect(resident.get_by_text("Study bundle ready", exact=True)).to_have_count(1)
            expect(resident.get_by_text("Study note available")).to_have_count(0)
            # Nothing that this server does not do. A phone has no use for a hint about its keys.
            expect(resident.get_by_role("heading", name="Literature")).to_have_count(0)
            expect(resident.locator(".flag-button kbd")).to_be_visible(visible=width > 600)
            _usable(resident)
            assert _cut_words(resident) == _cut_words(director) == []
            resident.screenshot(path=str(tmp_path / "pilot-today.png"), full_page=True)
            resident.keyboard.press("Tab")
            expect(resident.get_by_role("link", name="Skip to content")).to_be_focused()
            resident.keyboard.press("Enter")
            resident.keyboard.press("Tab")
            assert resident.evaluate("() => document.querySelector('main').contains(document.activeElement)")
            button(resident, "How to connect it").click()
            expect(resident.get_by_text(demo.url + "/mcp", exact=True)).to_be_visible()
            nav.get_by_text("Today").click()

            # A goal with its note and date, the program's objectives folded below, and one goal removed in two steps.
            button(resident, "Edit goal: Prepare for journal club").click()
            resident.get_by_label("Note (optional)").fill("Read the methods first")
            resident.get_by_label("Goal date (optional)").fill("2027-03-03")
            button(resident, "Save goal").click()
            expect(resident.get_by_text("Read the methods first", exact=True)).to_be_visible()
            expect(resident.get_by_text("By March 3, 2027", exact=True)).to_be_visible()
            expect(resident.get_by_text("Keep a prediction record")).not_to_be_visible()
            resident.get_by_text("Program objectives", exact=True).click()
            expect(resident.get_by_text("Keep a prediction record")).to_be_visible()
            resident.get_by_label("Personal goal").fill("Outline a seminar")
            button(resident, "Add goal").click()
            expect(resident.get_by_text("Saved.", exact=True)).to_be_focused()  # The emptied form keeps its button out of use.
            button(resident, "Remove: Outline a seminar").click()
            _usable(resident)
            button(resident, "Delete goal: Outline a seminar").click()
            expect(resident.get_by_text("Outline a seminar", exact=True)).to_have_count(0)

            # A dead spot in the building costs no words, and neither does a sign-in that ends.
            button(resident, "Flag a gap").click()
            box = resident.get_by_role("dialog")
            box.get_by_label("What were you unsure about?").fill("Private test question")
            assert resident.evaluate("() => Object.keys(localStorage)") == []
            resident.context.set_offline(True)
            button(box, "Save flag").click()
            expect(box.get_by_role("alert")).to_have_text(
                "Vademecum is not answering right now. Check what was saved, then try again in a few minutes.")
            lost = resident.get_by_text("You’re offline. Everything on this page stays here. Reconnect to save your work.")
            resident.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
            expect(lost).to_be_in_viewport()
            expect(box.get_by_label("What were you unsure about?")).to_have_value("Private test question")
            resident.context.set_offline(False)
            expect(lost).to_have_count(0)
            resident.context.clear_cookies()
            button(box, "Save flag").click()
            expect(box.get_by_role("alert")).to_contain_text("Your sign-in ended. What you typed is still here.")
            with resident.context.expect_page() as opened:
                box.get_by_role("link", name="Sign in again").click()
            enter(opened.value, student)
            opened.value.close()
            look_again(resident)
            expect(box.get_by_role("alert")).to_have_count(0)
            button(box, "Save flag").click()
            expect(resident.get_by_role("heading", name="Your question")).to_be_focused()
            expect(resident.get_by_text("Private test question", exact=True)).to_be_visible()
            expect(director.get_by_text("Private test question", exact=True)).to_have_count(0)

            # A gap without a bundle is cleared, too, and stays where it can be opened again.
            nav.get_by_text("Today").click()
            button(resident, "Prediction journal").click()
            expect(resident.get_by_role("heading", name="Study bundle requested")).to_be_visible()
            button(resident, "Clear this gap").click()
            expect(resident.get_by_text("Gap cleared. It had no finished study bundle. You can reopen it here.", exact=True)).to_be_focused()
            expect(resident.get_by_role("heading", name="Improvement Map")).to_be_visible()
            _usable(resident)
            button(resident, "Reopen: Prediction journal").click()
            expect(resident.get_by_role("heading", name="Study habits")).to_be_focused()
            nav.get_by_text("Today").click()
            topics = "See what other learners are reviewing"
            expect(button(director, topics)).to_have_count(0)
            button(resident, topics).click()
            expect(resident.get_by_text("No topics to show yet. Small groups stay hidden.")).to_be_visible()
            expect(button(resident, "Share my topic")).to_have_count(0)
            button(resident, "Try a fictional example").click()
            button(resident, "Surprise me").click()
            _usable(resident)
            button(resident, "Draft my question").click()
            expect(box.get_by_label("What were you unsure about?")).not_to_have_value("")
            resident.keyboard.press("Escape")
            expect(box).to_have_count(0)
            button(resident, topics).click()
            button(resident, "Comparison group").click()
            expect(resident.get_by_role("heading", name="Study bundle requested")).to_be_visible()
            expect(button(resident, "Clear this gap")).to_be_visible()

            button(director, "Curriculum coverage").click()
            expect(director.get_by_text("No matching passage", exact=True)).to_be_visible()
            expect(director.get_by_text("Partial match", exact=True)).to_be_visible()
            _usable(director)
            director.screenshot(path=str(tmp_path / "pilot-coverage.png"), full_page=True)

            def check_examples(expected):
                director.get_by_text("Test reference questions", exact=True).click()
                director.get_by_label("Reference questions", exact=True).fill(
                    "Comparison group\tMethods handout\t1\tSection 4\nUnlisted word\tNONE"
                )
                button(director, "Run reference check").click()
                expect(director.get_by_text(f"{expected} of 2 searches returned the expected result.")).to_be_visible()
                _usable(director)

            check_examples(1)
            expect(director.get_by_text("Missing from the first five")).to_be_visible()
            goal = director.get_by_role("listitem").filter(has_text="Describe a comparison group")
            button(goal, "Add missing material: Describe a comparison group").click()
            expect(director.get_by_role("heading", name="Add a source")).to_be_focused()
            director.get_by_label("Title", exact=True).fill("Methods handout")
            director.get_by_label("Attribution and permission").fill("Original program handout")
            director.get_by_label("Location", exact=True).fill("Section 4")
            passage = "Write down which comparison group you selected before discussing the exercise."
            director.get_by_label("Passage text").fill(passage)
            expect(button(director, "Save for review")).to_be_disabled()
            director.get_by_role("checkbox", name=re.compile("I confirm")).check()
            _usable(director)
            button(director, "Save for review").click()
            expect(director.get_by_text("On hold", exact=True)).to_be_visible()
            button(director, "Activate source").click()
            expect(button(director, "Put on hold")).to_be_visible()
            expect(director.get_by_text("Approve study note")).to_have_count(0)
            button(director, "Curriculum coverage").click()
            expect(goal.get_by_text("All terms matched", exact=True)).to_be_visible()
            check_examples(2)
            expect(director.get_by_text("Found at position 1")).to_be_visible()

            # The resident's assistant is the only model. These are the requests it would make.
            study = "Name the comparison group before you discuss the result."
            beyond = "Saying the choice aloud makes a later disagreement easier to notice."
            newer = "Name the comparison group in writing before the meeting starts."
            with demo.desk(student) as assistant:
                gaps = assistant.get("/api/flags").raise_for_status().json()
                gap = "/api/flags/" + next(item["id"] for item in gaps if item["text"] == "Comparison group")
                pending = assistant.post(gap + "/bundle/start", json={"words": [
                    "comparison group", "control group", "study arms", "placebo", "allocation"]}).raise_for_status().json()
                assert "Original program handout" not in str(pending)
                handle = next(item["handle"] for item in pending["sources"] if item["text"] == passage)
                assistant.post(gap + "/bundle", json={
                    "turn": pending["turn"],
                    "explanation": [
                        {"text": study, "basis": "source", "handle": handle, "quote": passage},
                        {"text": beyond, "basis": "new"},
                    ],
                    "flashcards": [{"front": f"Prompt {n}", "back": "The comparison group", "rests_on": [1]} for n in range(3)],
                    "podcast_script": [{"speaker": speaker, "text": " ".join(["baseline"] * 50), "rests_on": [1]} for speaker in "AB" * 7],
                }).raise_for_status()
                button(resident, "Check for a study bundle").click()
                expect(resident.get_by_role("heading", name="Waiting for its second check")).to_be_visible()
                expect(resident.get_by_text(study, exact=True)).to_have_count(0)
                check = assistant.post(gap + "/bundle/check/start", json={}).raise_for_status().json()
                assistant.post(gap + "/bundle/check", json={
                    "turn": check["turn"], "corrections": [], "missing": [], "outdated": [{"handle": handle, "note": newer}]}).raise_for_status()

            button(resident, "Check for a study bundle").click()
            expect(resident.get_by_text(study, exact=True)).to_be_visible()
            expect(resident.get_by_text("From Methods handout", exact=True)).to_be_visible()
            expect(resident.get_by_text("From your assistant", exact=True)).to_be_visible()
            expect(resident.get_by_text("not reviewed by faculty", exact=False).first).to_be_visible()
            expect(resident.get_by_text("Original program handout")).to_have_count(0)
            expect(resident.get_by_text("Section 4")).to_have_count(0)
            resident.get_by_text("Prompt 0", exact=True).click()
            expect(resident.get_by_text("The comparison group", exact=True).first).to_be_visible()
            expect(resident.get_by_role("heading", name="Podcast · about 5 minutes")).to_be_visible()
            expect(resident.get_by_text("There is no audio for this podcast.", exact=False)).to_be_visible()
            _put_recording(demo.root, study)
            button(resident, "Check for a study bundle").click()
            button(resident, "Listen").click()
            player = resident.get_by_label("Podcast", exact=True)
            expect(player).to_be_visible()
            # The second click of a double click. On the player's own controls it would stop the podcast.
            resident.wait_for_function("() => document.querySelector('audio').currentTime > 0")
            resident.mouse.down()
            resident.mouse.up()
            resident.wait_for_function("() => document.querySelector('audio').ended")
            expect(resident.get_by_role("link", name="Save the audio")).to_be_visible()
            _usable(resident)
            resident.screenshot(path=str(tmp_path / "pilot-bundle.png"), full_page=True)

            # What the assistant wrote itself stays with the resident. Its note about a source reaches the
            # director without the resident or the question.
            director.get_by_role("button", name=re.compile("^New material")).click()
            expect(director.get_by_text("Waiting for review · 2", exact=True)).to_be_visible()
            expect(button(director, "New material (2)")).to_be_visible()
            expect(director.get_by_text(newer, exact=True)).to_be_visible()
            expect(director.get_by_text(beyond, exact=True)).to_have_count(0)
            expect(director.get_by_text("Trial design")).to_have_count(0)
            with demo.desk(faculty) as second:
                batch = second.post("/api/director/proposals/review/start", json={}).raise_for_status().json()
                assert all(set(item) == {"handle", "kind", "text", "beside"} for item in batch["proposals"])
                assert "Trial design" not in str(batch) and "kgf_" not in str(batch)
                second.post("/api/director/proposals/review", json={
                    "turn": batch["turn"],
                    "verdicts": [{"handle": item["handle"], "verdict": "unsure" if item["text"] == newer else "accept"} for item in batch["proposals"]],
                }).raise_for_status()
            button(director, "Refresh").click()
            expect(director.get_by_text("Added to the library · 1", exact=True)).to_be_visible()
            expect(director.get_by_text("Waiting for review · 1", exact=True)).to_be_visible()
            expect(director.get_by_text("Left for you", exact=True)).to_be_visible()
            expect(director.get_by_text("Active", exact=True)).to_have_count(1)
            _usable(director)
            director.screenshot(path=str(tmp_path / "pilot-new-material.png"), full_page=True)

            button(resident, "Clear this gap").click()
            expect(resident.get_by_text("Gap cleared.", exact=False)).to_be_visible()
            expect(resident.get_by_text("Trial design", exact=True)).to_be_visible()
            expect(resident.locator(".arxive-list")).to_contain_text("1 review")
            button(resident, "Reopen question: Trial design").click()
            expect(resident.get_by_text(study, exact=True)).to_be_visible()

            # A director's hold reaches a bundle the resident has already been shown.
            button(director, "Sources").click()
            button(director, "Methods handout").click()
            button(director, "Put on hold").click()
            expect(button(director, "Activate source")).to_be_focused()  # It was out of use while it worked.
            button(resident, "Check for a study bundle").click()
            expect(resident.get_by_role("heading", name="A source changed")).to_be_visible()
            expect(resident.get_by_text(study, exact=True)).to_have_count(0)

            # It reaches someone who had read the bundle and cleared the question, too. Nothing reopens by itself.
            director.wait_for_timeout(600)  # Any sooner, a click in the same place is the second half of a double click.
            button(director, "Activate source").click()
            expect(button(director, "Put on hold")).to_be_visible()
            button(resident, "Check for a study bundle").click()
            button(resident, "Clear this gap").click()
            expect(resident.get_by_text("Gap cleared.", exact=False)).to_be_visible()
            director.wait_for_timeout(600)
            button(director, "Put on hold").click()
            expect(button(director, "Activate source")).to_be_visible()
            nav.get_by_text("Today").click()
            expect(button(resident, "Comparison group")).to_have_count(0)
            _usable(resident)
            button(resident, "See it in ArXive").click()
            expect(resident.get_by_text(
                "Your program has withdrawn or changed a source of what you read here. Reopen the question to build a new bundle.",
            )).to_be_visible()
            _usable(resident)
            button(resident, "Reopen question: Trial design").click()
            expect(resident.get_by_role("heading", name="A source changed")).to_be_visible()
            nav.get_by_text("Today").click()
            button(resident, topics).click()
            share = button(resident, "Share my topic")
            expect(share).to_be_disabled()
            resident.get_by_role("combobox", name=re.compile("Share one topic")).select_option("Evidence appraisal")
            share.click()
            expect(resident.get_by_text("You’ve contributed this week.")).to_be_visible()
            expect(resident.get_by_text("No topics to show yet. Small groups stay hidden.")).to_be_visible()
            nav.get_by_text("Improvement Map").click()
            expect(resident.get_by_text("Everything you have flagged")).to_be_visible()
            resident.get_by_text("Add an area from a report").click()
            resident.get_by_label("Report label").fill("Mock exam")
            resident.get_by_label("Exact report line").fill("Methods below benchmark")
            resident.get_by_label("Area as written").fill("Methods")
            resident.get_by_label("Reported standing").select_option("below")
            button(resident, "Add report area").click()
            expect(resident.get_by_text("Mock exam", exact=False)).to_be_visible()
            _usable(resident)
            resident.get_by_text("Record an exam result").click()
            resident.get_by_label("Exam", exact=True).fill("Sample exam")
            resident.get_by_label("Score or result").fill("88")
            button(resident, "Save result").click()
            expect(resident.get_by_text("Sample exam", exact=True)).to_be_visible()

            nav.get_by_text("Settings").click()
            expect(resident.get_by_role("heading", name="How you learn")).to_be_visible()
            for label in ("Literature settings", "Case series", "Subspecialties to watch", "Add a source"):
                expect(resident.get_by_text(label, exact=True)).to_have_count(0)
            _usable(resident)

            # The page that both roles have, by keyboard. Each step takes the pressed button away and goes on from another place.
            claude = OAuthClientInformationFull(client_id="app", client_name="Claude", redirect_uris=["https://claude.ai/callback"])
            demo.store.save_client(claude)
            demo.store.issue_tokens(client_id="app", scopes=["vademecum"], resource=None, access_ttl=600, refresh_ttl=600,
                                    learner_id=next(person.id for person in demo.store.list_learners() if person.handle == student.handle))
            button(resident, "Open your sign-in").press("Enter")
            expect(resident.get_by_role("heading", name="Your sign-in")).to_be_focused()
            assert resident.url == demo.url + "/sign-in"
            for step in ("Disconnect", "Disconnect now"):
                resident.get_by_role("button", name=re.compile(f"^{step}: Claude")).press("Enter")
            expect(resident.get_by_text("Claude was disconnected.", exact=True)).to_be_focused()
            _usable(resident)
            # Another passphrase. The open desk goes on with it.
            fields = ("Current passphrase", "New passphrase (at least 12 characters)", "The new passphrase again")
            for field, secret in zip(fields, ("not the passphrase", "a new demo passphrase", "a new demo passphrase"), strict=True):
                resident.get_by_label(field, exact=True).fill(secret)
            button(resident, "Change passphrase").click()
            expect(resident.get_by_role("alert")).to_have_text("Your current passphrase is not right.")
            resident.get_by_label(fields[0], exact=True).fill(student.passphrase)
            button(resident, "Change passphrase").click()
            expect(resident.get_by_text("Your passphrase is changed.", exact=False)).to_be_visible()
            for field in fields:
                expect(resident.get_by_label(field, exact=True)).to_have_value("")
            _usable(resident)
            button(director, "Your sign-in").click()
            expect(director.get_by_role("heading", name="Your sign-in")).to_be_visible()
            _usable(director)

            with resident.context.expect_page() as opened:
                resident.get_by_role("link", name="What is kept here, and who can open it").click()
            expect(opened.value.get_by_role("heading", name="What is kept here, and who can open it")).to_be_visible()
            opened.value.close()
            resident.get_by_text("Export or delete my records").click()
            with resident.expect_download() as downloaded:
                button(resident, "Download as a page").click()
            assert downloaded.value.suggested_filename == "vademecum.html"
            page = downloaded.value.path().read_text(encoding="utf-8")
            assert page.startswith("<!doctype html>") and "Private test question" in page
            with resident.expect_download() as downloaded:
                button(resident, "Download as a data file").click()
            assert downloaded.value.suggested_filename == "vademecum.json"
            tables = json.loads(downloaded.value.path().read_text())["tables"]
            assert len(tables["knowledge_gap_flags"]) == 4
            assert len(tables["learning_events"]) == 1
            assert len(tables["board_scores"]) == 1
            assert len(tables["exam_areas"]) == 1
            resident.get_by_text("Delete my workspace", exact=True).click()
            remove = button(resident, "Permanently delete my records")
            expect(remove).to_be_disabled()
            resident.get_by_label("Type “delete everything” to confirm").fill("delete everything")
            remove.click()
            expect(resident.get_by_role("heading", name="Sign in to Vademecum")).to_be_visible()
            expect(resident.get_by_text("Your records are deleted.", exact=False)).to_be_visible()
            _usable(resident)
            button(director, "Sources").click()
            expect(button(director, "Methods handout")).to_be_visible()

            # The page of someone whose access has ended offers their records and nothing else.
            leaver = sign_in(demo.enroll("north", "leaver"))
            button(leaver, "Write a question").click()
            leaver.get_by_role("dialog").get_by_label("What were you unsure about?").fill("Last question")
            button(leaver, "Save flag").click()
            expect(leaver.get_by_role("heading", name="Your question")).to_be_focused()
            account = next(person.id for person in demo.store.list_learners() if person.handle == "leaver")
            with closing(connect(demo.root / COMMON_DATABASE_FILENAME)) as db:
                membership.set_status(db, site_id="north", account=account, status="graduated")
            look_again(leaver)
            expect(leaver.get_by_text("Your access has ended. You can still download or delete your records.", exact=True)).to_be_visible()
            for gone in (leaver.get_by_role("navigation"), leaver.get_by_text("Last question"), button(leaver, "Flag a gap")):
                expect(gone).to_have_count(0)
            _usable(leaver)
            leaver.screenshot(path=str(tmp_path / "pilot-ended.png"), full_page=True)
            leaver.reload()
            with leaver.expect_download() as downloaded:
                button(leaver, "Download as a data file").click()
            flags = json.loads(downloaded.value.path().read_text())["tables"]["knowledge_gap_flags"]
            assert [flag["text"] for flag in flags] == ["Last question"]
            leaver.get_by_text("Delete my workspace", exact=True).click()
            leaver.get_by_label("Type “delete everything” to confirm").fill("delete everything")
            button(leaver, "Permanently delete my records").click()
            expect(leaver.get_by_role("heading", name="Sign in to Vademecum")).to_be_visible()

            # A week later the desk leads to the sign-in page, which says that nothing is lost.
            with closing(sqlite3.connect(demo.store.path)) as db, db:
                db.execute("UPDATE tokens SET expires_at = ?", (int(time.time()) - 60,))
            look_again(director)
            expect(director.get_by_text("Your sign-in ended. Your records are kept.", exact=True)).to_be_visible()
            _usable(director)
            assert blocked == [] and errors == []
        finally:
            for context in browser.contexts:
                context.close()
    assert not demo.root.exists()


def test_saving_in_the_built_chat_desk_starts_a_bundle_without_a_second_click(browser):
    """A real sandboxed card, OAuth and two services. Only the chat host and its writing are scripted."""
    import json

    import httpx
    from vademecum_mcp.widgets import APP_URI

    from scripts.pilot_demo import WORDS, Assistant, hosted, seed, written

    with hosted() as demo, httpx.Client(trust_env=False, timeout=30) as web, browser.new_context() as context:
        seed(demo)
        owner = demo.enroll("north", "widget")
        assistant = Assistant(web, demo.url + "/mcp", owner)
        assistant.connect()
        reply = assistant.ask("resources/read", uri=APP_URI).raise_for_status().text
        card = json.loads(reply[reply.index("{"):])["result"]["contents"][0]["text"]
        question = "When should I recall an answer before feedback?"
        later = "How can I practice recall before feedback?"
        messages, errors = [], []

        def handle(method, params):
            if method == "tools/call":
                assert params["name"] == "app_request"
                return {"structuredContent": assistant.call("app_request", **params["arguments"])}
            assert method == "ui/message" and params["role"] == "user"
            [block] = params["content"]
            messages.append(block["text"])
            assert question not in messages[-1] and later not in messages[-1] and "kgf_" not in messages[-1]
            ticket, = re.findall(r"ask_[0-9a-f]{32}", messages[-1])
            saved = assistant.call("resume_gap_bundle", ticket=ticket)
            assert saved["gap"]["text"] == [question, later][len(messages) - 1]
            flag = saved["id"]
            data = assistant.call("build_gap_bundle", flag_id=flag, ticket=ticket, words=WORDS)["data"]
            assert assistant.call("submit_gap_bundle", flag_id=flag, **written(data))["status"] == "needs_check"
            assert assistant.call("get_gap_bundle", flag_id=flag) == {"status": "needs_check"}
            check = assistant.call("check_gap_bundle", flag_id=flag)["data"]
            assert assistant.call("submit_gap_bundle_check", flag_id=flag, turn=check["turn"], corrections=[], missing=[])["status"] == "ready"
            return {}

        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", lambda route: route.abort())
        page.expose_function("handle", handle)
        chat = """<iframe sandbox="allow-scripts allow-forms" style="width:700px;height:800px"></iframe>
            <script>
            window.addEventListener('message', async ({ source, data }) => {
              if (source !== document.querySelector('iframe').contentWindow || !data.id) return
              const result = data.method === 'ui/initialize'
                ? {hostCapabilities: {message: {text: {}}}} : await handle(data.method, data.params)
              source.postMessage({jsonrpc: '2.0', id: data.id, result}, '*')
            })
            document.querySelector('iframe').src = 'https://widget.example/'
            </script>"""
        page.route("https://chat.example/", lambda route: route.fulfill(content_type="text/html", body=chat))
        page.route("https://widget.example/", lambda route: route.fulfill(content_type="text/html", body=card))
        page.clock.install()
        page.goto("https://chat.example/")
        desk = page.frame_locator("iframe")
        desk.get_by_role("button", name="Flag a gap").click(timeout=8000)
        desk.get_by_label("What were you unsure about?").fill(question)
        desk.get_by_role("button", name="Save flag").click()
        expect(desk.get_by_text("Study request sent to this chat.", exact=False)).to_be_visible()
        assert len(messages) == 1 and not errors
        [flag] = assistant.call("list_flags")["items"]
        assert flag["status"] == "open" and "bundle_request" not in flag
        assert assistant.call("get_gap_bundle", flag_id=flag["id"])["status"] == "ready"
        desk.get_by_role("button", name="Check for a study bundle").click()
        expect(desk.get_by_text("Answer from memory before you read the feedback.", exact=False).first).to_be_visible()
        assert len(messages) == 1 and not errors

        # No more actions in the chat once listening. A save in a separate browser starts its own bundle.
        desk.get_by_role("link", name="Settings").click()
        pickup = desk.get_by_role("switch", name="Build browser flags here")
        pickup.click()
        expect(pickup).to_have_attribute("aria-checked", "true")
        with demo.desk(owner) as client:
            browser_save = client.post("/api/flags", json={"text": later}).raise_for_status().json()
        page.clock.fast_forward(21_000)
        expect(desk.get_by_text("Study request sent to this chat.", exact=False)).to_be_visible()
        assert len(set(messages)) == len(messages) == 2 and not errors
        assert assistant.call("get_gap_bundle", flag_id=browser_save["id"])["status"] == "ready"
        page.clock.fast_forward(21_000)
        assert len(messages) == 2 and not errors


def test_a_director_adds_reads_and_holds_texts_on_a_phone(browser):
    """The desk and the server agree on every new request, and no page scrolls sideways."""
    from scripts.pilot_demo import hosted, populate

    with hosted() as demo:
        _, faculty = populate(demo)
        tab = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        tab.set_default_timeout(8000)
        tab.goto(demo.url + "/login")
        tab.get_by_label("Handle", exact=True).fill(faculty.handle)
        tab.get_by_label("Passphrase", exact=True).fill(faculty.passphrase)

        def press(label):
            tab.get_by_role("button", name=label, exact=True).click()

        def shows(text):
            expect(tab.get_by_text(text, exact=False).first).to_be_visible()
            _usable(tab)

        def lean_on(label, done, after=None):
            """Enter goes down and stays down until the button has the focus back. By then the keyboard repeats the key."""
            tab.get_by_role("button", name=label, exact=True).focus()
            tab.keyboard.down("Enter")
            shows(done)
            expect(tab.get_by_role("button", name=after or label, exact=True)).to_be_focused()
            tab.keyboard.down("Enter")
            tab.keyboard.up("Enter")

        changes = []
        tab.on("request", lambda request: changes.append(request.post_data_json["status"]) if request.method == "PATCH"
               else request.url.endswith("/readings/draw") and changes.append("drawn"))
        try:
            press("Sign in")
            press("Add source")
            press("Several short entries")
            tab.get_by_label("Source type").select_option("local")
            tab.get_by_label("Attribution and permission").fill("Chief residents")
            tab.get_by_role("checkbox").check()
            rows = tab.get_by_label("Topics and texts")
            rows.fill('Seminar room\t"Book it.\n\nAsk the ""front desk""."\nJournal club\tSee https://example.org')
            press("Save for review")
            shows("Nothing was saved. Row 2: remove the link, slide or picture.")
            rows.fill('Seminar room\t"Book it.\n\nAsk the ""front desk""."\nJournal club\tMeet on Tuesday.')
            press("Save for review")
            shows('Ask the "front desk".')
            press("I read these entries. Activate them")
            shows("2 of 2 active.")
            press("Back to library")

            tab.get_by_text("Hold a list", exact=True).click()
            tab.get_by_label("Titles to hold").fill("journal club · local practice\nWithdrawn chapter")
            press("Check the list")
            shows("1 active source would go on hold. 1 title is not in the library.")
            press("Put 1 source on hold")
            shows("1 source put on hold.")

            tab.get_by_label("Sources to draw").select_option("20")
            lean_on("Draw a sample", "Still to read: 2")
            tab.locator("li", has_text="Still to read").get_by_role("button", name="Seminar room", exact=True).click()
            tab.get_by_label("Read by").fill("Dr. Quill")
            tab.get_by_label("What you found").select_option("serious_fault")
            press("Save reading")
            shows("Read by Dr. Quill on")
            shows("On hold")
            press("Remove this name: Dr. Quill")
            press("Remove it from every reading: Dr. Quill")
            shows("Name removed. Read by faculty on")
            expect(tab).to_have_title("Source · Vademecum")
            press("Back to library")
            expect(tab.get_by_role("heading", name="Program library")).to_be_focused()
            expect(tab).to_have_title("Sources · Vademecum")
            shows("Read so far: 1 · Sound: 0 · Small fault: 0 · Serious fault: 1")

            press("New material (1)")
            press("Stage on hold: Compare your answer with two examples, not with one.")
            shows("staged by a director")
            expect(tab.get_by_role("heading", name="Waiting for review · 0")).to_be_focused()
            press("New material")
            tab.get_by_role("button", name="North teaching seminar", exact=True).click()
            shows("Disputed section")
            lean_on("Put on hold", "On hold", after="Activate source")

            press("Curriculum coverage")
            first = tab.get_by_label("Learning objective", exact=True)
            first.fill("Judge a survey")
            tab.get_by_label("Search terms", exact=True).fill("survey")
            first.evaluate("field => field.scrollIntoView({ block: 'end' })")
            tab.keyboard.press("Enter")
            expect(tab.get_by_role("heading", name="Judge a survey")).to_be_attached()
            expect(first).to_be_focused()
            expect(first).to_be_in_viewport()  # Although the list above it got longer.
            tab.get_by_text("Add several objectives", exact=True).click()
            tab.get_by_label("Objectives and search terms").fill("Plan a seminar\tseminar\nplan a SEMINAR\troom\nWeigh a cohort\tthe of")
            press("Add these objectives")
            shows("Added: 1 · Already there: 1 · Not added: 1")
            shows("Use one to twelve searchable terms.")
            assert changes == ["active", "active", "drawn", "held"]  # Each key that stayed down counted once.
        finally:
            tab.context.close()


def _at_rest(tab, where):
    """Where it lies once nothing that is still loading above it moves it any more."""
    last, box = None, where.bounding_box()
    while box != last:
        expect(tab.get_by_text("Loading…")).to_have_count(0)
        tab.wait_for_timeout(300)
        last, box = box, where.bounding_box()
    return box


def _double_click_where(tab, first, second, back):
    """Both clicks go to *first*, scrolled to where *second* appears with what the first click opens. *back* leaves that again."""
    lies_there = "([it, x, y]) => it.contains(document.elementFromPoint(x, y))"
    first.click()
    there = _at_rest(tab, second)
    back()
    here = _at_rest(tab, first)
    tab.evaluate("by => window.scrollBy(0, by)", here["y"] + here["height"] / 2 - there["y"] - there["height"] / 2)
    here = first.bounding_box()
    place = max(here["x"], there["x"]) + 6, there["y"] + there["height"] / 2
    assert tab.evaluate(lies_there, [first.element_handle(), *place])
    tab.clock.run_for(600)  # The way back is not the first half of anything.
    tab.mouse.click(*place)
    tab.wait_for_function(lies_there, arg=[second.element_handle(), *place], polling=50)
    tab.mouse.click(*place)
    expect(second).to_be_enabled()
    tab.clock.run_for(600)


def test_a_double_click_does_a_thing_once_and_does_not_take_it_back(browser):
    """The answer arrives between the two clicks and puts another button where the first one was."""
    from scripts.pilot_demo import hosted, populate
    from vademecum.db import COMMON_DATABASE_FILENAME, connect
    from vademecum.storage import knowledge, proposals

    with hosted() as demo:
        _, faculty = populate(demo)
        with closing(connect(demo.root / COMMON_DATABASE_FILENAME)) as db:
            chapter, *_ = [knowledge.add_document(
                db, site_id="north", title=f"Chapter {n}", source_kind="note", license="institution_owned", attribution="Teaching team",
                chunks=[("Page 1", f"Invented text {n}.")], staged=True) for n in range(80)]
            proposals.record(db, "north", [
                {"kind": "correction", "document_id": chapter, "chunk_index": 0, "body": f"Invented note {n}."} for n in range(3)])
        tab = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        tab.set_default_timeout(8000)
        tab.clock.install()
        changes = []
        tab.on("request", lambda request: request.method in ("PATCH", "POST") and "/api/director/" in request.url
               and changes.append(request.post_data_json.get("status") or request.post_data_json.get("action")))

        def button(label):
            return tab.get_by_role("button", name=label, exact=True)

        def twice(press, answered):
            """The clock stands still, however long the answer takes."""
            press()
            expect(answered).to_be_visible()
            press()
            expect(answered).to_be_visible()
            tab.clock.run_for(600)  # The next press is meant.

        def click(where):
            where.scroll_into_view_if_needed()
            box = where.bounding_box()
            return lambda: tab.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

        def enter():
            expect(tab.locator("button:focus")).to_be_enabled()
            tab.keyboard.press("Enter")

        on_hold, active = tab.get_by_text("On hold", exact=True), tab.get_by_text("Active", exact=True)
        try:
            tab.goto(demo.url + "/login")
            tab.get_by_label("Handle", exact=True).fill(faculty.handle)
            tab.get_by_label("Passphrase", exact=True).fill(faculty.passphrase)
            button("Sign in").click()
            tab.get_by_label("Filter by title").fill("chapter")
            tab.clock.pause_at(time.time() + 3600)
            button("Next").click(click_count=3)
            expect(tab.get_by_text("Showing 76–80 of 80", exact=True)).to_be_visible()  # Turning pages is no such action.

            tab.get_by_label("Filter by title").fill("chapter 0")
            button("Chapter 0").click()
            twice(click(button("Activate source")), active)
            twice(click(button("Put on hold")), on_hold)
            button("Activate source").focus()
            twice(enter, active)
            twice(enter, on_hold)
            button("Back to library").click()
            tab.get_by_label("Filter by title").fill("chapter 7")
            _double_click_where(tab, button("Chapter 78"), button("Activate source"), button("Back to library").click)
            expect(tab.get_by_role("heading", name="Chapter 78")).to_be_visible()
            button("New material (4)").click()
            twice(click(tab.get_by_role("button", name=re.compile("^Dismiss: ")).first), tab.get_by_role("heading", name="Waiting for review · 3"))
            assert changes == ["active", "held"] * 2 + ["dismiss"]
        finally:
            tab.context.close()


def test_a_click_presses_nothing_that_came_under_the_pointer_and_every_key_counts(browser):
    """The first click only opened a page or a box. By keyboard two goals can be dealt with as fast as someone can type."""
    from scripts.pilot_demo import assistant_builds, hosted, populate

    with hosted() as demo:
        student, faculty = populate(demo)
        with demo.desk(student, again=True) as desk:
            for n in range(8):
                flag = desk.post("/api/flags", json={"text": f"Invented question {n}"}).raise_for_status().json()
                if n < 4:
                    assistant_builds(desk, "/api/flags/" + flag["id"], "North")
                    desk.post(f"/api/flags/{flag['id']}/clear", json={}).raise_for_status()
            for n in (1, 2):
                desk.post("/api/learning-plan/items", json={"title": f"Goal {n}"}).raise_for_status()
        with demo.desk(faculty, again=True) as desk:  # The bundles go with their source, so a reopened question is a short page.
            source = next(doc for doc in desk.get("/api/director/sources").json() if doc["title"].startswith("North"))
            desk.patch("/api/director/sources/" + source["id"], json={
                "status": "held", "revision": source["revision"], "review_confirmed": False}).raise_for_status()
        tab = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        tab.set_default_timeout(8000)
        tab.clock.install()
        changes = []
        tab.on("request", lambda request: request.method != "GET" and "/api/" in request.url
               and changes.append((request.method, request.post_data_json)))

        def button(label):
            return tab.get_by_role("button", name=label, exact=True)

        def page(name):
            tab.get_by_role("navigation").get_by_text(name).click()

        try:
            tab.goto(demo.url + "/login")
            tab.get_by_label("Handle", exact=True).fill(student.handle)
            tab.get_by_label("Passphrase", exact=True).fill(student.passphrase)
            button("Sign in").click()
            expect(button("Invented question 7")).to_be_visible()
            tab.clock.pause_at(time.time() + 3600)
            clear = button("Clear this gap")
            _double_click_where(tab, button("Invented question 4"), clear, lambda: page("Today"))
            page("Today")
            _double_click_where(tab, button("Flag a question about Goal 1"), button("Save flag"), lambda: tab.keyboard.press("Escape"))
            tab.keyboard.press("Escape")
            assert changes == []

            button("Complete goal: Goal 1").focus()
            tab.keyboard.press("Enter")
            expect(tab.get_by_role("listitem").filter(has_text="Goal 2")).to_be_focused()
            tab.keyboard.press("Tab")
            tab.keyboard.press("Tab")
            expect(button("Complete goal: Goal 2")).to_be_focused()
            tab.keyboard.press("Enter")
            tab.get_by_text("Completed goals", exact=True).click()
            expect(button("Reopen goal: Goal 2")).to_be_visible()
            assert changes == [("PATCH", {"status": "completed"})] * 2

            page("ArXive")
            again = tab.get_by_role("button", name=re.compile("^Reopen question: ")).last
            _double_click_where(tab, again, clear, lambda: page("ArXive"))
            assert changes[2:] == [("PATCH", {"status": "open"})] * 2  # Once to look where the button is, and once by two clicks.
        finally:
            tab.context.close()


def test_a_resident_answers_a_practice_question_by_keyboard_on_a_phone(browser, monkeypatch):
    """With the questions turned on (ADR 0052). The first choice counts, and the page says it again on return."""
    from scripts.pilot_demo import QUESTION, hosted, populate

    monkeypatch.setenv("VADEMECUM_QUESTIONS_ENABLED", "true")
    with hosted() as demo:
        student, _ = populate(demo)
        tab = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        tab.set_default_timeout(8000)

        def opens():
            tab.get_by_role("button", name="Recall before feedback", exact=True).click()
            expect(tab.get_by_role("heading", name="Practice questions")).to_be_visible()
            expect(tab.get_by_text("Invented patients. Written by your assistant, not reviewed by faculty.", exact=True)).to_be_visible()
            expect(tab.get_by_text(QUESTION["stem"], exact=True)).to_be_visible()
            _no_overflow(tab)

        try:
            tab.goto(demo.url + "/login")
            tab.get_by_label("Handle", exact=True).fill(student.handle)
            tab.get_by_label("Passphrase", exact=True).fill(student.passphrase)
            tab.get_by_role("button", name="Sign in", exact=True).click()
            opens()
            choices = tab.get_by_role("group", name=QUESTION["lead_in"]).get_by_role("radio")
            expect(choices).to_have_count(5)
            expect(tab.get_by_text(QUESTION["answer"]["why"])).to_have_count(0)
            answer = tab.get_by_role("button", name="Answer: Question 1 of 1")
            expect(answer).to_be_disabled()
            choices.first.focus()
            tab.keyboard.press("ArrowDown")
            expect(choices.nth(1)).to_be_checked()
            tab.keyboard.press("Tab")
            expect(answer).to_be_focused()
            tab.keyboard.press("Enter")
            said = "You chose B. That is not the best choice. The best choice is E: Write down her answer from memory"
            result = tab.get_by_text(said, exact=True)
            expect(result).to_be_focused()
            for reason in (QUESTION["answer"], *QUESTION["others"]):
                expect(tab.get_by_text(reason["why"], exact=True)).to_be_visible()
            _no_overflow(tab)

            tab.reload()
            opens()
            expect(result).to_be_visible()
            expect(result).not_to_be_focused()
            expect(choices).to_have_count(0)
            tab.get_by_role("navigation").get_by_text("Improvement Map").click()
            tab.get_by_text("Learning history", exact=True).click()
            expect(tab.get_by_text("Practice question answered · incorrect", exact=False)).to_be_visible()
        finally:
            tab.context.close()


def test_a_saved_page_of_records_opens_offline_on_a_phone_and_prints_dark_on_white(browser, tmp_path):
    """The download as a resident finds it on their own disk, years later."""
    from vademecum.api import records_page
    from vademecum.db import apply_migrations, connect
    from vademecum.storage import flags, learning_plan, own_records

    with closing(connect(tmp_path / "records.sqlite3")) as db:
        apply_migrations(db)
        flags.create_flag(db, text="What does the abbreviation " + "M" * 200 + " stand for?", topic="Trial design")
        learning_plan.add_board_score(db, exam_name="Sample exam", score_value=88, score_label="", taken_on=None)
        records = own_records.collect(db, in_use=lambda texts: True)
    saved = tmp_path / "vademecum.html"
    saved.write_text(records_page.page(records), encoding="utf-8")
    context = browser.new_context(viewport={"width": 390, "height": 900}, color_scheme="dark", offline=True)
    try:
        tab = context.new_page()
        asked, said = [], []
        tab.on("request", lambda request: asked.append(request.url))
        tab.on("console", lambda line: said.append(line.text))
        tab.goto(saved.as_uri())
        colors = "() => { const seen = getComputedStyle(document.body); return [seen.color, seen.backgroundColor] }"
        assert tab.evaluate(colors) == ["rgb(225, 237, 246)", "rgb(20, 22, 26)"]
        _usable(tab)
        tab.get_by_role("link", name="Exam scores").click()
        expect(tab.get_by_text("Sample exam")).to_be_in_viewport()
        tab.emulate_media(media="print")
        assert tab.evaluate(colors) == ["rgb(24, 47, 69)", "rgb(255, 255, 255)"]
        expect(tab.get_by_role("navigation")).not_to_be_visible()
        assert {address.partition("#")[0] for address in asked} == {saved.as_uri()} and said == []
    finally:
        context.close()
