"""What a resident downloads: all of it, readable, with nothing of the library's or the server's own in it."""

import json
import re
from contextlib import closing
from html.parser import HTMLParser

import pytest
from hosted import (
    answer,
    auth,
    check,
    make_flag,
    publish,
    read,
    ready_bundle,
    script,
    start,
    submit,
    visibility,
)
from hosted import (
    pilot as pilot_fixture,  # noqa: F401 - registers the shared pilot fixture
)
from vademecum.api import records_page
from vademecum.db import apply_migrations, connect
from vademecum.storage import bundles, own_records

LABEL = "Built by your assistant and machine checked. Not reviewed by faculty."
# Every column of a resident's database that the hosted server can fill. What is left out is named in own_records.LEFT_OUT.
IN_IT = {
    "knowledge_gap_flags": "id text topic status created_at updated_at addressed_at",
    "gap_bundles": "id flag_id explanation flashcards podcast_script pronunciations podcast_minutes status created_at checked_at",
    "gap_questions": "id bundle_id number stem lead_in choices answer rests_on state chosen created_at answered_at",
    "learning_events": "id flag_id session_id event_type outcome score created_at",
    "resident_learning_plans": "id title status created_at updated_at",
    "resident_plan_items": "id plan_id origin title description status due_on created_at updated_at",
    "board_scores": "id exam_name score_value score_label taken_on created_at",
    "exam_reports": "id display_name media_type byte_size text status status_detail created_at updated_at parsed_at",
    "exam_areas": "id report_id ordinal topic specialty_id standing quote note created_at",
    "learner_profile": "id preferences podcast_minutes updated_at",
    "literature_topics": "id label query enabled last_checked_at last_status last_failure consecutive_failures next_due_at created_at"
                         " updated_at",
    "literature_checks": "id topic_id trigger status failure_category result_count new_count started_at finished_at",
    "literature_records": "id pmid doi title journal abstract published_on provider_date publication_types retracted corrected is_notice"
                          " correction_notes url priority first_seen_at updated_at",
    "literature_topic_records": "id topic_id record_id check_id state why_relevant first_seen_at updated_at",
    "app_state": "key value updated_at",
}
# Tables of the personal product. The hosted server never writes to them.
PERSONAL = {
    "board_attempts", "board_cycle_entries", "board_questions", "build_batches", "case_entries", "curated_articles",
    "encyclopedia_entries", "encyclopedia_records", "evidence_links", "flashcard_reviews", "flashcards", "gap_sessions",
    "generation_runs", "learning_items", "learning_point_sources", "learning_point_topics", "learning_points",
    "literature_ratings", "map_positions", "notes", "page_changes", "page_topics", "pending_turns", "piles", "podcast_episodes",
    "podcast_listens", "review_events", "schematics", "socratic_openings", "socratic_sessions", "source_images",
    "source_segments", "sources", "topic_specialties", "tutor_attempts", "tutor_cycle_entries", "tutor_question_anchors",
    "tutor_questions",
}


def download(pilot, actor="learner"):
    reply = pilot.get("/api/workspace/export", headers=auth(actor))
    assert reply.status_code == 200, reply.text
    return reply.json()


def page(pilot, actor="learner"):
    reply = pilot.get("/api/workspace/export?format=page", headers=auth(actor))
    assert reply.status_code == 200, reply.text
    return reply.text


def database(pilot):
    """The learner's own, opened beside the server."""
    return closing(connect(pilot.app.state.settings.data_dir / "learners/private_learner/vademecum.sqlite3"))


class Read(HTMLParser):
    """What a browser would find in a page: its elements, their attributes and the words between them."""

    def __init__(self, text):
        super().__init__()
        self.elements, self.attributes, self.words = [], [], []
        self.feed(text)
        self.text = " ".join(" ".join(self.words).split())

    def handle_starttag(self, tag, attrs):
        self.elements.append(tag)
        self.attributes += attrs

    def handle_data(self, data):
        self.words.append(data)


def fill(pilot):
    """One of each thing a resident can keep here. Returns the library text and the open question with a bundle."""
    h = auth("learner")
    doc = publish(pilot)
    question = make_flag(pilot, "How does masking work?\nIs <b>it</b> needed & \"useful\"?", "Trial design")
    ready_bundle(pilot, question, pronunciations=[{"word": "masking", "sounds_like": "MASK ing"}],
                 outdated=[{"handle": "E1", "note": "Report who was masked."}])
    for path, words in (
        ("/api/learning-plan/items", {"title": "Read a trial a week", "description": "Methods first.", "due_on": "2027-03-20"}),
        ("/api/board-scores", {"exam_name": "ITE", "score_value": 24, "taken_on": "2026-05-12"}),
        ("/api/board-scores", {"exam_name": "Mock exam", "score_label": "Pass"}),
        ("/api/pilot/report-areas",
         {"report": "Practice exam", "line": "Statistics below benchmark", "topic": "Statistics", "standing": "below"}),
        ("/api/literature/topics", {"label": "Trial methods", "query": "randomized masking"}),
    ):
        assert pilot.post(path, headers=h, json=words).status_code == 201, path
    profile = {"preferences": "Tables first.\nShort lines.", "podcast_minutes": 5}
    assert pilot.put("/api/learner-profile", headers=h, json=profile).status_code == 200
    return doc, question


def test_a_new_table_or_column_is_noticed(tmp_path):
    """Whoever adds one decides whether the page shows it, or names it in LEFT_OUT with the reason."""
    with closing(connect(tmp_path / "records.sqlite3")) as db:
        apply_migrations(db)
        names = [name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
        live = {name: {row["name"] for row in db.execute(f"PRAGMA table_info({name})")} for name in names}
        out = {name.partition(".")[::2] for name in own_records.LEFT_OUT}
        assert {table for table, column in out if column} <= IN_IT.keys()
        for table, columns in IN_IT.items():
            assert live.pop(table) == {*columns.split()} | {column for name, column in out if name == table}, table
        assert set(live) == PERSONAL | {table for table, column in out if not column}
        assert {name for name, columns in own_records.JSON_COLUMNS.items() if not {*columns} <= {*IN_IT[name].split(), "handles"}} == set()

        # And should nobody notice, it is in the download all the same.
        db.execute("CREATE TABLE later_things (id TEXT, words TEXT)")
        db.execute("INSERT INTO later_things VALUES ('one', 'kept')")
        db.execute("ALTER TABLE board_scores ADD COLUMN later TEXT")
        db.execute("INSERT INTO board_scores (id, exam_name, created_at, later) VALUES ('score_1', 'ITE', '2026-12-26', 'kept')")
        tables = own_records.collect(db, in_use=lambda texts: True)["tables"]
    assert tables["later_things"] == [{"id": "one", "words": "kept"}] and tables["board_scores"][0]["later"] == "kept"


def test_the_download_says_what_it_is_and_what_it_leaves_out(pilot):
    doc, question = fill(pilot)
    records = download(pilot)
    about, tables = records["vademecum_export"], records["tables"]
    assert list(records) == ["vademecum_export", "tables"]
    assert list(about) == ["what_this_is", "made_at", "not_in_it", "how_to_read_it", "left_out"]
    for missing in ("sign-in name", "when you joined, signed in or chose a new passphrase", "when they were used", "conversations",
                    "recordings", "log", "backup copies"):
        assert missing in " ".join(about["not_in_it"])
    assert about["left_out"] == own_records.LEFT_OUT and all(about["left_out"].values())
    explained = re.findall(r"'(\w+)'", about["how_to_read_it"])
    assert "found_out_of_date" in explained and all(f'"{name}"' in json.dumps(tables) for name in explained)
    assert {"gap_bundle_turns", "schema_migrations", "sync_log", "sync_state"} <= about["left_out"].keys()

    assert list(tables)[:3] == ["knowledge_gap_flags", "gap_bundles", "resident_plan_items"]
    empty = {"gap_questions", "learning_events", "literature_checks", "literature_records", "literature_topic_records"}
    assert tables.keys() == IN_IT.keys() - empty  # What holds nothing is not listed.
    for name, rows in tables.items():
        for row in rows:
            assert not [column for column in row if f"{name}.{column}" in own_records.LEFT_OUT]
            assert {*IN_IT[name].split()} <= row.keys()

    def strings(value):
        if isinstance(value, str):
            return [value]
        parts = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
        return [one for part in parts for one in strings(part)]

    assert not [one for one in strings(records) if one.startswith(("[", "{"))]  # No JSON inside a string.
    text = json.dumps(records)
    for library in (doc["id"], "doc_", "chn_", "turn_", doc["attribution"], "Page 4", "north_internal", "private_learner", '"E1"'):
        assert library not in text, library
    assert not re.search(r"[0-9a-f]{64}", text)

    bundle, = tables["gap_bundles"]
    assert (bundle["flag_id"], bundle["status"], bundle["about"]) == (question.rpartition("/")[2], "ready", LABEL)
    assert bundle["explanation"] == [
        {"text": "A statement taken from the first source.", "source": "Journal club methods",
         "quote": "Compare allocation concealment with"},
        {"text": "A statement the assistant looked up.", "source": None, "quote": None, "note": bundles.OWN},
    ]
    assert bundle["flashcards"][0] == {"front": "Question 0", "back": "Answer", "rests_on": [1]}
    assert bundle["podcast_script"] == script() and bundle["pronunciations"] == [{"word": "masking", "sounds_like": "MASK ing"}]
    assert bundle["sources"] == [{"title": "Journal club methods", "found_out_of_date": ["Report who was masked."]}]


def test_the_download_is_of_one_moment(pilot):
    """What is written while it is being made is in the next one."""
    fill(pilot)

    def meanwhile(_):
        later = {"exam_name": "Mock exam", "score_label": "Pass"}
        return pilot.post("/api/board-scores", headers=auth("learner"), json=later).status_code == 201

    with database(pilot) as db:
        scores = [len(own_records.collect(db, in_use=meanwhile)["tables"]["board_scores"]) for _ in range(2)]
    assert scores == [2, 3]


def test_what_the_assistant_was_given_stays_after_the_bundle_and_the_download_says_so(pilot):
    fill(pilot)
    with database(pilot) as db:
        left = [tuple(row) for row in db.execute("SELECT kind, status FROM gap_bundle_turns ORDER BY kind")]
    assert left == [("build", "used"), ("check", "used")]
    reason = download(pilot)["vademecum_export"]["left_out"]["gap_bundle_turns"]
    assert reason == "When your assistant last began to build or to check a bundle, and which library texts it was given."


def test_each_bundle_says_what_the_desk_would_say_and_keeps_its_full_text(pilot):
    h = auth("learner")
    publish(pilot)
    other = publish(pilot, title="Placebo", chunks=[{"locator": "Page 1", "body": "A placebo looks like the drug and does nothing."}])

    def built(text, topic, **report):
        flag = make_flag(pilot, text, topic)
        assert submit(pilot, flag, answer(start(pilot, flag).json())).json()["status"] == "needs_check"
        if report:
            check(pilot, flag, **report)
        return flag

    unchecked = built("How does masking work?", "Unchecked")
    held = built("Who is masked by allocation?", "Held", missing=["Who measures the result."])
    ready = built("When is masking possible?", "Ready", corrections=[])
    reworded = built("Is masking kept?", "Reworded", corrections=[])
    cleared = built("Is allocation concealed by masking?", "Cleared", corrections=[])
    outdated = built("What does a placebo look like?", "Outdated", corrections=[])
    both = built("Is a placebo a drug?", "Cleared and outdated", corrections=[])
    pilot.patch(reworded, headers=h, json={"text": "Is masking kept to the end?"})
    for flag in (cleared, both):
        assert pilot.post(flag + "/clear", headers=h, json={}).json()["cleared"]
    visibility(pilot, other, "held")

    expected = {unchecked: "needs_check", held: "held", ready: "ready", reworded: "reworded", cleared: "ready",
                outdated: "outdated", both: "outdated"}
    for flag in (unchecked, held, ready, outdated):  # Where the desk has something to say, the download says the same.
        assert read(pilot, flag)["status"] == expected[flag]
    assert read(pilot, reworded) == {"status": "none"}
    found = {"/api/flags/" + bundle["flag_id"]: bundle for bundle in download(pilot)["tables"]["gap_bundles"]}
    assert {flag: bundle["status"] for flag, bundle in found.items()} == expected
    for bundle in found.values():
        assert (bundle["about"] == LABEL) == (bundle["status"] == "ready")
        assert [line["text"] for line in bundle["explanation"]] == [
            "A statement taken from the first source.", "A statement the assistant looked up."]
        assert [line["text"] for line in bundle["podcast_script"]] == [line["text"] for line in script()] and len(bundle["flashcards"]) == 3
    for status, reason in (("needs_check", "second check is not finished"), ("held", "incomplete"), ("outdated", "withdrew"),
                           ("reworded", "changed the question")):
        about = next(bundle["about"] for bundle in found.values() if bundle["status"] == status)
        assert about.startswith(("The desk does not show this bundle", "The desk no longer shows this bundle")) and reason in about

    text = page(pilot)
    shown = Read(text)
    assert shown.text.count("A statement the assistant looked up. From your assistant") == 7
    for sentence in own_records.ABOUT.values():
        assert sentence in shown.text
    for each in (text, json.dumps(download(pilot))):
        assert "approved" not in each.lower() and "verified" not in each.lower()


def test_every_line_of_the_assistants_own_is_marked_also_before_the_check(pilot):
    publish(pilot)
    question = make_flag(pilot, "How does masking work?", "Trial design")
    cards = [{"front": "From the text", "back": "Masking", "rests_on": [1]},
             {"front": "From the assistant", "back": "Masking", "rests_on": [1, 2]},
             {"front": "With a figure of its own", "back": "Mask at least 40 people", "rests_on": [1]}]
    talk = [{"speaker": "B", "text": "Masking always works", "rests_on": []}, *script()]

    def marked():
        bundle = download(pilot)["tables"]["gap_bundles"][-1]
        return bundle["status"], [[line.get("note") for line in bundle[part]] for part in ("explanation", "flashcards", "podcast_script")]

    submit(pilot, question, answer(start(pilot, question).json(), flashcards=cards, podcast_script=talk))
    marks = [[None, bundles.OWN], [None, bundles.OWN, bundles.OWN], [bundles.OWN] + [None] * 15]
    assert marked() == ("needs_check", marks)
    assert check(pilot, question).json() == {"status": "ready"}
    assert marked() == ("ready", marks)
    # A line that the check itself found to be the assistant's own keeps its mark.
    submit(pilot, question, answer(start(pilot, question).json()))
    check(pilot, question, beyond=["C1"], corrections=[{"line": "C2", "why": "Too short.", "back": "A longer answer"}])
    assert marked() == ("needs_check", [[None, bundles.OWN], [bundles.OWN, None, None], [None] * 15])


def test_the_page_can_be_read_without_vademecum(pilot):
    _, question = fill(pilot)
    reply = pilot.get("/api/workspace/export?format=page", headers=auth("learner"))
    assert reply.headers["content-type"] == "text/html; charset=utf-8"
    assert reply.headers["content-disposition"] == 'attachment; filename="vademecum.html"'
    shown = Read(reply.text)
    for words in (
        "How does masking work? Is <b>it</b> needed & \"useful\"?", "Trial design", "Open. Written on ", LABEL,
        "A statement taken from the first source. From Journal club methods: “Compare allocation concealment with”",
        "A statement the assistant looked up. From your assistant", "Question 0 Answer", "Host A masking masking",
        "Your assistant found “Journal club methods” out of date and wrote instead: Report who was masked. From your assistant",
        "Read a trial a week Methods first. Active. Written on ", "Due March 20, 2027.",
        "ITE 24 Taken on May 12, 2026", "Mock exam Pass Written on ",
        "Statistics , below the mark Practice exam: “Statistics below benchmark”",
        "Tables first. Short lines. Podcast length: about 5 minutes", "Trial methods Search words: randomized masking",
        "Not in it: Your sign-in name", "The server's log and its backup copies.", "The data file has them",
    ):
        assert words in shown.text, words
    assert "History" not in shown.text  # A part with nothing in it is not on the page.
    assert pilot.post(question + "/clear", headers=auth("learner"), json={}).json()["cleared"]
    later = Read(page(pilot)).text
    assert "Cleared on " in later and "Cleared with its study bundle Trial design" in later
    assert "There is nothing in it yet." in Read(page(pilot, "peer")).text


def test_the_page_names_what_only_the_json_has(pilot):
    publish(pilot, title="Placebo groups", chunks=[{"locator": "Page 1", "body": "A placebo helps with masking."}])  # Read, not quoted.
    fill(pilot)
    shown = Read(page(pilot)).text

    def missing(value, name):
        """Where the phrases stand that are not on the page. A number, a date or a state is a single word."""
        if isinstance(value, dict):
            return set().union(*(missing(one, f"{name}.{key}") for key, one in value.items()))
        if isinstance(value, list):
            return set().union(*(missing(one, name) for one in value))
        return {name} if isinstance(value, str) and " " in value and " ".join(value.split()) not in shown else set()

    assert missing(download(pilot)["tables"], "") == {
        ".gap_bundles.sources.title", ".gap_bundles.pronunciations.sounds_like",
        ".gap_bundles.explanation.note",  # The page has a shorter mark.
        ".exam_areas.note", ".exam_reports.status_detail", ".resident_learning_plans.title",  # The server wrote them, not a person.
    }
    for named in ("the titles of library texts that your assistant read but did not quote", "how to say the hard words in your podcasts"):
        assert named in shown


def test_a_finished_bundle_and_the_newer_one_under_way_are_both_on_the_page(pilot):
    fill(pilot)
    records = download(pilot)
    finished, = records["tables"]["gap_bundles"]
    newer = finished | {"about": own_records.ABOUT["needs_check"], "created_at": "2099-01-02T03:04:05.000Z"}
    records["tables"]["gap_bundles"].append(newer)
    shown = Read(records_page.page(records)).text
    places = [shown.index(words) for words in ("built on January 2, 2099", newer["about"], LABEL)]
    assert places == sorted(places) and shown.count("Study bundle, built on") == 2


def test_the_page_runs_nothing_and_asks_no_address_whatever_was_written(pilot):
    fill(pilot)
    assert pilot.post(make_flag(pilot, "Masking") + "/clear", headers=auth("learner"), json={}).status_code == 200
    with database(pilot) as db:
        db.execute("INSERT INTO learning_events (id, flag_id, event_type, outcome, created_at)"
                   " SELECT 'evt_1', id, 'practice', 'self_assessed', created_at FROM knowledge_gap_flags LIMIT 1")
        db.execute("INSERT INTO gap_questions (id, bundle_id, number, stem, lead_in, choices, answer, rests_on, state, chosen, created_at,"
                   " answered_at) SELECT 'question_1', id, 1, 'A case.', 'What next?', ?, 'A', '[1]', 'ready', 'B', created_at, created_at"
                   " FROM gap_bundles", (json.dumps([{"text": "Mask", "why": "It hides the group."}] * 5),))
    records = download(pilot)
    bad = """--></title></style><script src="https://evil.example/x.js">alert('1')</script><img src=x onerror="alert(2)">"""

    def poisoned(value):
        if isinstance(value, dict):  # An id only ties the rows together.
            return {name: one if name in ("id", "flag_id", "bundle_id", "report_id") else poisoned(one) for name, one in value.items()}
        return [poisoned(one) for one in value] if isinstance(value, list) else bad if isinstance(value, str) else value

    clean, harmed = Read(records_page.page(records)), Read(records_page.page(poisoned(records)))
    # Not one element more or less. All that was written is there as words.
    assert sorted(harmed.elements) == sorted(clean.elements) and sorted(harmed.attributes) == sorted(clean.attributes)
    assert "script" not in clean.elements and harmed.text.count("evil.example") > 40
    assert {name for name, _ in clean.attributes} == {"lang", "charset", "http-equiv", "content", "name", "class", "id", "href"}
    places = {value for name, value in clean.attributes if name == "id"}
    assert {value for name, value in clean.attributes if name == "href"} == {f"#{place}" for place in places} and len(places) == 7
    policy = "default-src 'none'; style-src 'unsafe-inline'"  # A saved page has no server to send one along.
    assert ("content", policy) in clean.attributes
    assert not re.search(r"url\(|@import|https?:|//", records_page.STYLE)


def test_only_the_resident_in_a_browser_gets_the_download_and_the_server_keeps_no_copy(pilot, monkeypatch):
    fill(pilot)
    make_flag(pilot, "Quillmark question", "Peer topic", actor="peer")
    root = pilot.app.state.settings.data_dir
    before = {path.relative_to(root) for path in root.rglob("*")}
    addresses = [f"/api/workspace/export{form}" for form in ("", "?format=json", "?format=page")]
    for address in addresses:
        mine, theirs = (pilot.get(address, headers=auth(name)) for name in ("learner", "peer"))
        assert "masking" in mine.text and "Quillmark" not in mine.text and mine.headers["cache-control"] == "no-store"
        assert "Quillmark" in theirs.text and "masking" not in theirs.text
        assert pilot.get(address).status_code == 401
        assert pilot.get(address, headers=auth("faculty")).status_code == 403
    assert {path.relative_to(root) for path in root.rglob("*")} == before
    for wrong in ("pdf", "", "PAGE"):
        assert pilot.get(f"/api/workspace/export?format={wrong}", headers=auth("learner")).status_code == 422
    monkeypatch.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)  # An assistant's sign-in.
    for address in addresses:
        reply = pilot.get(address, headers=auth("learner"))
        assert reply.status_code == 403 and "masking" not in reply.text


@pytest.mark.parametrize("day, shown", [
    ("2026-12-03T23:59:59.000Z", "December 3, 2026"), ("2026-05-12", "May 12, 2026"), ("next spring", "next spring"), ("", ""),
])
def test_a_date_that_someone_typed_never_stops_the_page(day, shown):
    assert records_page._day(day) == shown
