"""Real isolated databases, no model, external calls, or live identities."""

import re
from contextlib import closing
from datetime import UTC, date, datetime, timedelta

import pytest
from conftest import LOCAL_ORIGIN, refusing_factory
from fastapi.testclient import TestClient
from hosted import (
    DRAFT,
    answer,
    auth,
    make_flag,
    publish,
    read,
    ready_bundle,
    stage,
    start,
    submit,
    visibility,
)
from hosted import (
    pilot as pilot_fixture,  # noqa: F401 - registers the shared pilot fixture
)
from vademecum.app import create_app
from vademecum.config import ConfigError, Settings
from vademecum.db import connect
from vademecum.storage import membership
from vademecum.tenancy import StaticResolver, deleted_since


def test_fail_closed_and_no_implicit_workspace(pilot):
    assert pilot.get("/api/health").json()["pilot_enabled"]
    for path in ("/api/flags", "/api/pilot/access", "/api/learning-plan"):
        assert pilot.get(path).status_code == 401
        assert pilot.get(path, headers=auth("unassigned")).status_code == 403
    for path in ("/api/flags", "/api/learning-plan", "/api/workspace/export", "/api/board-scores", "/api/arxive"):
        assert pilot.get(path, headers=auth("faculty")).status_code == 403
    profile = pilot.get("/api/pilot/access", headers=auth("faculty"))
    assert profile.json()["role"] == "director" and profile.json()["program"] == "North"
    assert "north_internal" not in profile.text and "private_faculty" not in profile.text
    assert pilot.app.state.workspaces.known() == []
    for path in ("/api/knowledge/search?q=renal", "/api/piles", "/api/encyclopedia", "/api/flashcards", "/api/tutor/board", "/api/socratic", "/api/model/status"):
        assert pilot.get(path, headers=auth("learner")).status_code == 404
    assert pilot.app.state.workspaces.known() == []


def test_the_health_check_reads_the_common_database_and_nobodys_own(pilot, tmp_path):
    assert pilot.get("/api/health").json()["database"] == "ok" and pilot.app.state.workspaces.known() == []
    pilot.app.state.common_database_path = tmp_path / "empty.sqlite3"
    assert pilot.get("/api/health").status_code == 503
    assert not pilot.app.state.common_database_path.exists()


def test_after_a_crash_the_server_says_that_it_hangs_up(pilot, monkeypatch):
    """It hangs up in any case. Not told so, the gateway could send the next resident's request into that connection."""
    def crash():
        raise RuntimeError("simulated unexpected error")

    monkeypatch.setattr("vademecum.api.routes_health._latest_migration_version", crash)
    crashed = TestClient(pilot.app, base_url=LOCAL_ORIGIN, raise_server_exceptions=False).get("/api/health")
    assert (crashed.status_code, crashed.headers["connection"]) == (500, "close")


def test_the_desk_learns_whom_to_ask_and_where_the_terms_are(pilot):
    settings = pilot.app.state.settings
    stand(pilot, "peer", status="suspended")
    for contact, terms, told in (
        ("", "", (None, None)),
        (" help@example.org ", " https://example.org/terms ", ("help@example.org", "https://example.org/terms")),
        ("(919) 555-0100", "http://example.org/terms", ("(919) 555-0100", None)),
        ("  ", "javascript:alert(1)", (None, None)),
    ):
        pilot.app.state.settings = settings.model_copy(update={"support_contact": contact, "terms_url": terms})
        for name in ("learner", "faculty"):
            profile = pilot.get("/api/pilot/access", headers=auth(name)).json()
            assert (profile["contact"], profile["terms"]) == told
        for name, code in (("unassigned", "not_enrolled"), ("peer", "access_paused")):  # Both are told to ask.
            error = pilot.get("/api/pilot/access", headers=auth(name)).json()["error"]
            assert (error["code"], error["contact"], error["terms"]) == (code, *told)


def test_resident_preferences_never_enable_a_personal_feed_or_legacy_suggestions(pilot):
    h = auth("learner")
    for path in ("/api/cases/feeds", "/api/cases/refresh", "/api/literature/suggestions"):
        assert pilot.get(path, headers=h).status_code == 404
    response = pilot.get("/api/cases/settings", headers=h)
    assert "Codex" not in response.text
    series = response.json()["catalogue"][0]["id"]
    saved = pilot.put("/api/cases/settings", headers=h, json={"enabled": True, "series": {series: False}})
    assert saved.status_code == 200
    assert not saved.json()["enabled"] and not saved.json()["fetches_here"]
    assert not pilot.get("/api/cases/settings", headers=h).json()["series"][series]
    assert pilot.get("/api/literature/topics", headers=h).json() == []


def test_pilot_cannot_attach_a_personal_source(pilot):
    h = auth("learner")
    flag = {"text": "prediction", "pile_id": "pile_hidden"}
    assert pilot.post("/api/flags", headers=h, json=flag).status_code == 409
    saved = pilot.post("/api/flags", headers=h, json={"text": "prediction"}).json()
    assert pilot.patch("/api/flags/" + saved["id"], headers=h, json=flag).status_code == 409
    assert pilot.get("/api/flags", headers=h).json() == [saved]


def test_a_gap_that_is_saved_again_after_a_lost_reply_is_saved_once(pilot):
    def save(actor="learner", **gap):
        reply = pilot.post("/api/flags", headers=auth(actor), json={"text": "When is DKA resolved?", **gap})
        assert reply.status_code == 201
        return reply.json()

    first, filed = save(), save(topic="Ketoacidosis")
    assert save(text=" When is DKA resolved?\n") == first and save(topic="ketoacidosis") == filed  # Topics keep the resident's own label.
    assert len({f["id"] for f in (first, filed, save(topic="Potassium"), save(text="When is it resolved?"))}) == 4
    assert save("peer")["id"] != first["id"] and len(pilot.get("/api/flags", headers=auth("peer")).json()) == 1
    # A cleared gap that comes back is a new one.
    assert pilot.post(f"/api/flags/{first['id']}/clear", headers=auth("learner"), json={}).status_code == 200
    assert save()["id"] != first["id"]
    assert len(pilot.get("/api/flags", headers=auth("learner")).json()) == 5


def test_workspace_kept_if_session_revocation_is_unconfirmed(pilot, monkeypatch):
    h = auth("learner")
    flag = pilot.post("/api/flags", headers=h, json={"text": "prediction"}).json()
    monkeypatch.setattr(pilot.app.state.token_resolver, "revoke_all_for", lambda _: 0)
    response = pilot.request("DELETE", "/api/workspace", headers=h, json={"confirm": "delete everything"})
    assert response.status_code == 409
    assert pilot.get("/api/flags", headers=h).json() == [flag]
    assert not deleted_since(pilot.app.state.settings.resolve_data_dir(), "20000101T000000Z")      # Nothing says that they were deleted.


def test_warm_sessions_lose_access_on_graduation_suspension_and_expiration(pilot):
    h = auth("learner")
    assert pilot.get("/api/flags", headers=h).status_code == 200
    with closing(connect(pilot.app.state.common_database_path)) as db:
        for status in ("graduated", "suspended"):
            membership.set_status(db, site_id="north_internal", account="private_learner", status=status)
            assert pilot.get("/api/flags", headers=h).status_code == 403
            assert pilot.post("/api/flags", headers=h, json={"text": "refused"}).status_code == 403
            membership.set_status(db, site_id="north_internal", account="private_learner", status="active")
        membership.set_status(db, site_id="north_internal", status="suspended")
        assert pilot.get("/api/pilot/access", headers=auth("faculty")).status_code == 403
        assert pilot.get("/api/workspace/export", headers=h).status_code == 403
        assert pilot.get("/api/flags", headers=auth("guest")).status_code == 200
        membership.set_status(db, site_id="north_internal", status="active")
        assert pilot.get("/api/flags", headers=h).json() == []
        for end in ("2000-01-01", "invalid", None):
            db.execute("UPDATE site_residents SET access_ends_at = ? WHERE resident_id = 'private_learner'", (end,))
            assert pilot.get("/api/board-scores", headers=h).status_code == 403
        with pytest.raises(ValueError):
            membership.enroll(db, account="private_learner", site_id="south_internal", role="director", through=None)


def test_the_last_day_counts_in_full(pilot):
    last = datetime.now(UTC).date() + timedelta(days=9)
    with closing(connect(pilot.app.state.common_database_path)) as db:
        membership.enroll(db, account="private_learner", site_id="north_internal", role="resident", through=last)
        membership.enroll(db, account="private_faculty", site_id="north_internal", role="director", through=None)
        end = db.execute("SELECT access_ends_at FROM site_residents WHERE resident_id = 'private_learner'").fetchone()[0]
    assert end == f"{last + timedelta(days=1)}T12:00:00+00:00"  # Past midnight in Hawaii, where the day ends last.
    assert pilot.get("/api/pilot/access", headers=auth("learner")).json()["last_day"] == last.isoformat()
    assert pilot.get("/api/pilot/access", headers=auth("faculty")).json()["last_day"] is None


def stand(pilot, actor, *, site="active", **change):
    """Give an enrollment or the whole site another state than the operator did."""
    with closing(connect(pilot.app.state.common_database_path)) as db:
        db.execute("UPDATE sites SET status = ? WHERE id = 'north_internal'", (site,))
        for column, value in change.items():
            db.execute(f"UPDATE site_residents SET {column} = ? WHERE resident_id = ?", (value, f"private_{actor}"))


def refusal(reply):
    return reply.json()["error"]["code"] if reply.status_code == 403 else reply.status_code


NOT_YET = "You are signed in, but your program has not let you in yet. Tell them the handle you chose. This page opens by itself."
PAUSED = "Your access is paused. Your records are kept. Ask your program about it."
ENDED = "Your access has ended. You can still download or delete your records."


@pytest.mark.parametrize(("actor", "change", "code", "sentence"), [
    ("unassigned", {}, "not_enrolled", NOT_YET),
    ("learner", {"status": "suspended"}, "access_paused", PAUSED),
    ("learner", {"site": "suspended"}, "access_paused", PAUSED),
    ("faculty", {"site": "suspended"}, "access_paused", PAUSED),
    # A pause counts before an end, and nobody can say whether a missing or unreadable last day has passed.
    ("learner", {"site": "suspended", "status": "graduated"}, "access_paused", PAUSED),
    ("learner", {"status": "suspended", "access_ends_at": "2000-01-01"}, "access_paused", PAUSED),
    ("learner", {"access_ends_at": "invalid"}, "access_paused", PAUSED),
    ("learner", {"access_ends_at": None}, "access_paused", PAUSED),
    ("learner", {"status": "graduated"}, "access_ended", ENDED),
    ("learner", {"access_ends_at": "2000-01-01"}, "access_ended", ENDED),
    ("faculty", {"status": "graduated"}, "access_ended", "Your access has ended."),
    ("faculty", {"access_ends_at": "2000-01-01"}, "access_ended", "Your access has ended."),
])
def test_a_refusal_says_whether_access_has_not_begun_is_paused_or_has_ended(pilot, monkeypatch, actor, change, code, sentence):
    stand(pilot, actor, **change)
    refused = pilot.get("/api/flags", headers=auth(actor))
    assert (refused.status_code, refused.json()["error"]["code"], refused.json()["error"]["message"]) == (403, code, sentence)
    outlasts = [("GET", "/api/pilot/access"), ("GET", "/api/workspace/export"), ("DELETE", "/api/workspace")]
    if sentence != ENDED:
        assert {refusal(pilot.request(*request, headers=auth(actor))) for request in outlasts} == {code}
    # An assistant is always refused, and not told about a page.
    monkeypatch.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
    assert {refusal(pilot.request(*request, headers=auth(actor))) for request in outlasts} == {code}
    assert "page opens" not in pilot.get("/api/pilot/access", headers=auth(actor)).text


def every_answer(pilot, actor):
    """What each request there is gets: the code of its refusal, or its status."""
    answers = {
        f"{method.upper()} {path}": refusal(pilot.request(method, re.sub("{.*?}", "x", path), headers=auth(actor)))
        for path, methods in pilot.app.openapi()["paths"].items() for method in methods
    }
    assert answers.pop("GET /api/health") == 200 and len(answers) > 60
    return answers


def test_only_three_requests_outlast_a_residents_access_and_none_of_an_assistant(pilot, monkeypatch):
    assert set(every_answer(pilot, "unassigned").values()) == {"not_enrolled"}
    stand(pilot, "learner", status="graduated")
    answers = every_answer(pilot, "learner")
    assert {request: answer for request, answer in answers.items() if answer != "access_ended"} == {
        "GET /api/pilot/access": 200, "GET /api/workspace/export": 200, "DELETE /api/workspace": 422}
    monkeypatch.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
    assert set(every_answer(pilot, "learner").values()) == {"access_ended"}


def test_a_resident_whose_access_has_ended_takes_their_records_and_deletes_them(pilot):
    h, choice = auth("learner"), {"confirm": "delete everything"}
    question = make_flag(pilot)
    make_flag(pilot, "Someone else's question", actor="peer")
    assert pilot.get("/api/pilot/access", headers=h).json()["ended"] is False
    stand(pilot, "learner", status="graduated")
    access = pilot.get("/api/pilot/access", headers=h).json()
    assert access["ended"] is True and access["role"] == "resident" and access["program"] == "North"
    kept = pilot.get("/api/workspace/export", headers=h).json()["tables"]["knowledge_gap_flags"]
    assert [question.endswith(row["id"]) for row in kept] == [True]
    assert pilot.patch(question, headers=h, json={"status": "addressed"}).status_code == 403
    assert pilot.request("DELETE", "/api/workspace", headers=h, json=choice).json()["deleted"]
    assert pilot.get("/api/workspace/export", headers=h).status_code == 401
    assert [flag["text"] for flag in pilot.get("/api/flags", headers=auth("peer")).json()] == ["Someone else's question"]


def test_a_directors_assistant_learns_where_the_desk_is_and_cannot_ask_its_way_in(pilot, monkeypatch):
    monkeypatch.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
    refused = pilot.get("/api/pilot/access?reviewing=true&leaving=true", headers=auth("faculty"))
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "browser_only"
    assert refused.json()["error"]["message"] == "Open the browser desk to manage your program."


def test_a_program_cannot_answer_a_personal_client_after_a_restart(pilot):
    headers = {**auth("peer"), "X-Vademecum-Profile": "personal"}
    assert pilot.get("/api/health", headers=headers).status_code == 503
    assert pilot.post("/api/flags", headers=headers, json={"text": "Wrong desk"}).status_code == 503
    assert pilot.get("/api/flags", headers=auth("peer")).json() == []


def test_personal_restart_is_independent_of_both_program_roles(pilot, tmp_path):
    owner = Settings(data_dir=tmp_path / "personal", model_provider="host", literature_enabled=False, cases_enabled=False)
    with TestClient(create_app(owner), base_url=LOCAL_ORIGIN) as client:
        note = client.post("/api/notes", json={"title": "My notebook", "body_md": "Example for independent study."})
        assert note.status_code == 201
        client.put("/api/preferences", json={"visible_tabs": ["notes", "foundation"]}).raise_for_status()
        flag = pilot.post("/api/flags", headers=auth("peer"), json={"text": "How does spaced practice work?"})
        assert flag.status_code == 201 and flag.json()["bundle_request"]
        for account in ("peer", "faculty"):
            for path in ("/api/notes", "/api/preferences", "/api/piles"):
                assert pilot.get(path, headers=auth(account)).status_code in (403, 404)
        assert client.get("/api/director/sources").status_code == 404
    with TestClient(create_app(owner), base_url=LOCAL_ORIGIN) as client:
        assert client.get("/api/notes/" + note.json()["id"]).json()["body_md"] == "Example for independent study."
        assert client.get("/api/preferences").json()["visible_tabs"] == ["today", "notes", "foundation", "settings"]
        assert client.get("/api/flags").json() == []
        assert [row["id"] for row in pilot.get("/api/flags", headers=auth("peer")).json()] == [flag.json()["id"]]


def test_personal_service_refuses_requests_from_a_running_pilot_gateway(tmp_path):
    settings = Settings(data_dir=tmp_path / "personal", model_provider="host", literature_enabled=False)
    app = create_app(settings, transport_factory=refusing_factory())
    with TestClient(app, base_url=LOCAL_ORIGIN) as client:
        headers = {"X-Vademecum-Profile": "hosted-pilot"}
        assert client.post("/api/flags", headers=headers, json={"text": "prediction"}).status_code == 503
        assert client.get("/api/flags", headers=headers).status_code == 503
        assert client.get("/api/flags").json() == []


def test_cannot_reopen_pilot_directory_in_legacy_mode_or_adopt_old_data(tmp_path):
    root = tmp_path / "records"
    hosted = Settings(data_dir=root, tenancy="multi", model_provider="host", pilot_enabled=True)
    with pytest.raises(ConfigError):
        hosted.model_copy(update={"tenancy": "single"}).prepare()
    hosted.prepare()
    with pytest.raises(ConfigError):
        Settings(data_dir=root).prepare()
    personal = tmp_path / "personal"
    personal.mkdir()
    (personal / "learners").mkdir()
    with pytest.raises(ConfigError):
        hosted.model_copy(update={"data_dir": personal}).prepare()


def coverage(pilot, terms, actor="faculty"):
    reply = pilot.post("/api/director/coverage", json={"terms": terms}, headers=auth(actor))
    assert reply.status_code == 200
    return reply.json()


def test_rights_confirmation_and_attribution_are_required(pilot):
    for change in ({"source_kind": "lecture"}, {"chunks": [{"locator": "Slide 7", "body": "Copied slide text."}]},
                   {"license": "unknown"}, {"rights_confirmed": False}, {"rights_confirmed": 1},
                   {"attribution": "   "}, {"site_id": "south_internal"}, {"chunks": []}, {"status": "active"}):
        response = pilot.post("/api/director/sources", headers=auth("faculty"), json={**DRAFT, **change})
        assert response.status_code == 422
        assert DRAFT["title"] not in response.text
    assert pilot.get("/api/director/sources", headers=auth("faculty")).json() == []
    assert pilot.post("/api/director/sources", headers=auth("learner"), json=DRAFT).status_code == 403
    assert pilot.post("/api/director/coverage", headers=auth("learner"), json={"terms": "allocation"}).status_code == 403
    assert pilot.app.state.workspaces.known() == []


@pytest.mark.parametrize("text", [
    "Masking hides it. See slide deck 4 for the figure.", "Masking starts with the therapy.Key points follow.",
    "Masking comes before the labs.BMP is drawn at noon.",
])
def test_ordinary_text_is_imported_kept_and_sent(pilot, text):
    """Words that only sound like a slide or a picture. A missing space makes "key" look like the ending of a file name."""
    read_from = pilot.post("/api/director/extract", headers=auth("faculty"), files={"file": ("notes.txt", text.encode(), "text/plain")})
    assert [chunk["body"] for chunk in read_from.json()["chunks"]] == [text]
    publish(pilot, title="Trial design", chunks=read_from.json()["chunks"])
    assert [source["text"] for source in start(pilot, make_flag(pilot, "masking", topic=None)).json()["sources"]] == [text]


def test_a_refused_source_says_which_part_has_a_slide_or_a_picture(pilot):
    def passages(*parts):
        return {"chunks": [{"locator": locator, "body": body} for locator, body in parts]}

    fine = ("Page 1", "Masking hides the treatment.")
    for change, place in (
        ({"attribution": "Zebra conference PowerPoint"}, "The attribution"), ({"title": "Zebra slide deck"}, "The title"),
        (passages(fine, ("Slide 4", "Zebra")), "Passage 2"), (passages(fine, fine, ("Page 3", "Zebra\nSlide 9: zebra")), "Passage 3"),
        (passages(("Page 1", "Zebra ZEBRA_1.BMP")), "Passage 1"), (passages(("Page 1", "Open zebra.key first.")), "Passage 1"),
        (passages(("Page 1", "![zebra](x)")), "Passage 1"), (passages(("Page 1", "Zebra, from the PowerPoint.")), "Passage 1"),
    ):
        refused = pilot.post("/api/director/sources", headers=auth("faculty"), json={**DRAFT, **change})
        assert refused.status_code == 422 and "zebra" not in refused.text.casefold()
        reason, = [field["problem"] for field in refused.json()["error"]["fields"]]
        assert reason == (f"Value error, {place} has a slide or a picture, or names one, such as “Slide 4”, “PowerPoint” or "
                          "“figure.png”. Use text without them.")
    file = {"file": ("notes.txt", b"Masking hides it.\n\nOpen the file zebra.png first.", "text/plain")}
    refused = pilot.post("/api/director/extract", headers=auth("faculty"), files=file)
    assert refused.status_code == 409 and "zebra" not in refused.text
    assert refused.json()["error"]["message"].startswith("Section 1 of this file has a slide or a picture, or names one, ")


def test_versioned_publication_and_site_search(pilot):
    held = stage(pilot)
    assert held["status"] == "held" and held["passage_count"] == 1
    assert coverage(pilot, "masking")["status"] == "none"
    url = "/api/knowledge/search?q=masking"
    assert pilot.get(url, headers=auth("learner")).status_code == 404
    active = visibility(pilot, held, "active")
    visibility(pilot, held, "held", expected=409)
    visibility(pilot, active, "held", actor="other", expected=404)
    visibility(pilot, active, "held", actor="learner", expected=403)
    assert pilot.get(f"/api/director/sources/{held['id']}", headers=auth("other")).status_code == 404
    assert pilot.get("/api/director/sources", headers=auth("other")).json() == []
    assert coverage(pilot, "masking", "other")["status"] == "none"
    assert pilot.get(url, headers=auth("guest")).status_code == 404
    assert all(pilot.get(url, headers=auth(role)).status_code == 404 for role in ("learner", "peer", "faculty"))
    found = coverage(pilot, "How do I compare allocation-concealment with masking?")
    assert found["status"] == "all_terms" and found["passages"][0]["locator"] == "Page 4"
    assert found["passages"][0]["body"] == DRAFT["chunks"][0]["body"]
    assert coverage(pilot, "masking placebo")["status"] == "partial"
    assert coverage(pilot, 'placebo OR "unknown" ***')["status"] == "none"
    assert coverage(pilot, "and how?")["status"] == "none"
    replacement = stage(pilot, replaces_id=active["id"], chunks=[{"locator": "p. 1", "body": "Randomisation methods."}])
    assert coverage(pilot, "masking")["status"] == "all_terms"
    published = visibility(pilot, replacement, "active")
    assert published["version"] == 2
    assert coverage(pilot, "masking")["status"] == "none"
    assert coverage(pilot, "randomisation")["status"] == "all_terms"
    visibility(pilot, active, "active", expected=409)
    visibility(pilot, published, "held")
    assert coverage(pilot, "randomisation")["status"] == "none"
    assert pilot.get(url, headers=auth("learner")).status_code == 404


def test_a_version_in_use_stands_above_the_one_it_replaced(pilot):
    """Both change in the same moment. Without a rule a random number would decide."""
    for n in range(10):
        visibility(pilot, stage(pilot, title=f"Lecture {n}", replaces_id=publish(pilot, title=f"Lecture {n}")["id"], license="open_license"), "active")
    listed = [(doc["title"], doc["version"]) for doc in pilot.get("/api/director/sources", headers=auth("faculty")).json()]
    assert listed == [(f"Lecture {n}", version) for n in reversed(range(10)) for version in (2, 1)]


def test_today_and_detailed_search_agree_on_the_best_published_passage(pilot):
    from vademecum.storage.coverage import match

    for label in ("Z lecture", "A lecture"):
        visibility(pilot, stage(pilot, title=label), "active")
    stage(pilot, title="A hidden draft")
    visibility(pilot, stage(pilot, title="B lecture", chunks=[
        {"locator": "Section 2", "body": "Masking and allocation are distinct."},
        {"locator": "Section 3", "body": "Use the prediction journal."},
    ]), "active")
    with closing(connect(pilot.app.state.common_database_path)) as db:
        for question in (
            "masking", "How do allocation and masking compare?", "allocation concealment masking",
            "allocation masking journal", "masking journal", "unlisted term", "What is the",
            "allocation masking journal unseen extra", "masking absent nowhere",
            "allocation concealment masking prediction journal distinct alpha beta gamma delta echo zeta thirteen",
            'masking OR "masking" NOT concealment', "prediction journal",
        ):
            preview = match(db, "north_internal", question, limit=1)
            full = match(db, "north_internal", question)
            assert preview["status"] == full["status"]
            assert preview["passages"] == full["passages"][:1]
            assert match(db, "south_internal", question, limit=1)["status"] == "none"


def test_faculty_reference_checks_measure_exact_locations_and_nonmatches(pilot):
    location = {"title": DRAFT["title"], "version": 1, "locator": "Page 4"}
    path = "/api/director/reference-check"
    examples = [
        {"question": "How does allocation concealment work in trials?", "expected": location},
        {"question": "masking", "expected": {**location, "version": 2}},
        {"question": "masking", "expected": {**location, "locator": "Page 5"}},
        {"question": "prediction record", "expected": None},
        {"question": "masking", "expected": None},
    ]
    def run(role="faculty", items=examples):
        return pilot.post(path, headers=auth(role), json={"examples": items})

    doc = stage(pilot)
    assert run("learner").status_code == 403
    assert not run().json()["results"][0]["passed"]
    visibility(pilot, doc, "active")
    distractor = stage(pilot, title="Additional lecture")
    visibility(pilot, distractor, "active")
    response = run()
    assert response.status_code == 200
    assert "concealment" not in response.text and DRAFT["title"] not in response.text
    rows = response.json()["results"]
    assert [row["passed"] for row in rows] == [True, False, False, True, False]
    assert rows[0] == {"rank": 2, "status": "partial", "truncated": False, "passed": True}
    assert rows[1]["status"] == "all_terms" and rows[1]["rank"] is None
    assert [item["passed"] for item in run("other").json()["results"]] == [False, False, False, True, True]
    # Typed from the page, a title or a location can have other capitals and spaces. The label of a local text is part of its title.
    publish(pilot, title="Zebra calls", source_kind="local", chunks=[{"locator": "Page 1", "body": "Zebra calls go to the desk."}])
    typed = [{"question": "zebra", "expected": {"title": title, "version": 1, "locator": "page  1"}}
             for title in ("ZEBRA calls  · local practice", "Zebra calls")]
    assert [row["rank"] for row in run(items=typed).json()["results"]] == [1, None]
    for malformed in ([], examples * 11, [{"question": "masking"}],
                      [{"question": "what is an", "expected": None}],
                      [{**examples[0], "site_id": "south_internal"}]):
        assert run(items=malformed).status_code == 422
    for i in range(4):
        visibility(pilot, stage(pilot, title=f"Additional source {i}"), "active")
    assert not run().json()["results"][0]["passed"]  # Sixth place is outside the visible results.
    assert pilot.app.state.workspaces.known() == []


def test_shared_objectives_are_read_only_without_copying_into_resident_records(pilot):
    url = "/api/director/objectives"
    goal = {"title": "Trial design", "terms": "allocation masking"}
    assert pilot.post(url, json=goal, headers=auth("learner")).status_code == 403
    result = pilot.post(url, json=goal, headers=auth("faculty"))
    assert result.status_code == 201
    assert pilot.app.state.workspaces.known() == []
    objective_id = result.json()["id"]
    assert pilot.post(url, json=goal, headers=auth("faculty")).status_code == 409
    assert pilot.get("/api/learning-plan", headers=auth("guest")).json()["items"] == []
    for actor in ("learner", "peer"):
        items = pilot.get("/api/learning-plan", headers=auth(actor)).json()["items"]
        assert len(items) == 1 and items[0]["origin"] == "program" and items[0]["id"] == objective_id
        assert pilot.patch(f"/api/learning-plan/items/{objective_id}", headers=auth(actor), json={"status": "completed"}).status_code == 409
        assert "resident_plan_items" not in pilot.get("/api/workspace/export", headers=auth(actor)).json()["tables"]
    assert pilot.delete(f"{url}/{objective_id}", headers=auth("other")).status_code == 404
    assert pilot.delete(f"{url}/{objective_id}", headers=auth("faculty")).status_code == 204
    assert pilot.get("/api/learning-plan", headers=auth("learner")).json()["items"] == []


def test_a_resident_removes_their_own_goal_and_score_in_the_browser_and_nobody_else_can(pilot, monkeypatch):
    h, resolver = auth("learner"), pilot.app.state.token_resolver
    objective = pilot.post("/api/director/objectives", headers=auth("faculty"), json={"title": "Trial design", "terms": "masking"}).json()
    goal, required = (pilot.post("/api/learning-plan/items", headers=h, json={"title": title}).json()
                      for title in ("Prepare a private seminar", "Present on rounds"))
    own, = pilot.app.state.common_database_path.parent.glob("learners/*/vademecum.sqlite3")
    with closing(connect(own)) as db:
        db.execute("UPDATE resident_plan_items SET origin = 'program' WHERE id = ?", (required["id"],))
    score = pilot.post("/api/board-scores", headers=h, json={"exam_name": "Private practice form", "score_value": 24}).json()
    plan = pilot.get("/api/learning-plan", headers=h).json()["items"]
    assert [item["id"] for item in plan] == [goal["id"], required["id"], objective["id"]]
    urls = f"/api/learning-plan/items/{goal['id']}", f"/api/board-scores/{score['id']}"
    for url in urls:
        # Another resident has no such record, and a director has none at all.
        for actor, code in (("peer", 404), ("guest", 404), ("faculty", 403), ("unassigned", 403)):
            assert pilot.delete(url, headers=auth(actor)).status_code == code, (url, actor)
        assert pilot.delete(url).status_code == 401
        with monkeypatch.context() as assistant:
            assistant.setattr(resolver, "is_desk_token", lambda _: False)
            assert pilot.delete(url, headers=h).status_code == 403
    refused = pilot.delete(f"/api/learning-plan/items/{objective['id']}", headers=h)
    assert refused.status_code == 409 and refused.json()["error"]["message"] == "Only the program can remove a required objective."
    assert pilot.delete(f"/api/learning-plan/items/{required['id']}", headers=h).status_code == 404
    assert pilot.get("/api/learning-plan", headers=h).json()["items"] == plan
    assert pilot.get("/api/board-scores", headers=h).json() == [score]
    for url in urls:
        assert pilot.delete(url, headers=h).status_code == 204
        assert pilot.delete(url, headers=h).status_code == 404
    assert pilot.get("/api/learning-plan", headers=h).json()["items"] == plan[1:]
    assert pilot.get("/api/board-scores", headers=h).json() == []
    assert "rivate" not in pilot.get("/api/workspace/export", headers=h).text


def test_clearing_a_read_bundle_files_a_private_review_and_shares_nothing(pilot):
    doc = publish(pilot)
    h = auth("learner")
    url = make_flag(pilot, "What is masking?", topic="Trial design")
    make_flag(pilot, "privateword", topic=None)
    for path in ("/coverage", "/study", "/reviews"):  # No library search and no prepared answer.
        assert pilot.post(url + path, headers=h, json={}).status_code == 404
    ready_bundle(pilot, url)
    assert pilot.get(url + "/bundle", headers=auth("peer")).status_code == 404
    assert pilot.get(url + "/bundle", headers=auth("faculty")).status_code == 403
    shown = pilot.get(url + "/bundle", headers=h).text
    for hidden in (doc["id"], doc["attribution"], "north_internal"):
        assert hidden not in shown
    assert pilot.get("/api/learning-events", headers=h).json() == []
    assert pilot.get("/api/arxive", headers=h).json()["entries"] == []
    assert pilot.post(url + "/clear", headers=auth("peer"), json={}).status_code == 404
    assert pilot.post(url + "/clear", headers=h, json={"grade": "correct"}).status_code == 422
    receipt = pilot.post(url + "/clear", headers=h, json={}).json()
    assert receipt["cleared"] and pilot.post(url + "/clear", headers=h, json={}).json() == receipt
    assert pilot.get(url + "/bundle", headers=h).text == shown  # It can be read again.
    result = pilot.get("/api/arxive", headers=h).json()["entries"]
    assert len(result) == 1 and result[0]["title"] == "Trial design" and result[0]["review_count"] == 1
    assert pilot.get("/api/arxive", headers=auth("peer")).json()["entries"] == []
    events = pilot.get("/api/learning-events", headers=h).json()
    assert len(events) == 1 and events[0]["event_type"] == "review" and events[0]["score"] is None
    export = pilot.get("/api/workspace/export", headers=h)
    assert "attachment" in export.headers["content-disposition"] and "privateword" in export.text
    with closing(connect(pilot.app.state.common_database_path)) as db:
        stored = "\n".join(db.iterdump())
        assert "privateword" not in stored and "What is masking" not in stored
    assert "privateword" not in pilot.get(f"/api/director/sources/{doc['id']}", headers=auth("faculty")).text
    new = make_flag(pilot, topic="  trial   DESIGN ")
    assert pilot.get("/api/arxive", headers=h).json()["entries"] == []
    pilot.patch(new, headers=h, json={"status": "addressed"})
    assert len(pilot.get("/api/arxive", headers=h).json()["entries"]) == 1
    pilot.patch(url, headers=h, json={"text": "A different question"})
    assert pilot.get("/api/arxive", headers=h).json()["entries"] == []


def test_a_gap_can_be_cleared_without_a_bundle_and_leaves_no_review(pilot):
    h = auth("learner")
    url = make_flag(pilot, "What is masking?")
    assert pilot.post(url + "/clear", headers=h, json={}).json() == {"id": None, "reviewed_at": None, "cleared": True}
    assert pilot.get("/api/arxive", headers=h).json()["entries"] == []


def test_a_gap_waits_for_a_source_and_the_library_outlives_the_workspace(pilot):
    h = auth("learner")
    url = make_flag(pilot, "Masking", topic=None)
    assert start(pilot, url).json()["sources"] == []
    first = publish(pilot)
    ready_bundle(pilot, url)
    held = visibility(pilot, first, "held")
    assert read(pilot, url) == {"status": "outdated"} and start(pilot, url).json()["sources"] == []
    visibility(pilot, held, "active")
    assert read(pilot, url) == {"status": "outdated"}  # Built on an earlier review of the source.
    ready_bundle(pilot, url)
    pilot.patch(url, headers=h, json={"text": "Explain masking"})
    assert read(pilot, url) == {"status": "none"}  # A new question needs its own bundle.
    ready_bundle(pilot, url)
    assert pilot.post(url + "/clear", headers=h, json={}).status_code == 200
    assert pilot.get("/api/arxive", headers=h).json()["entries"][0]["title"] == "Explain masking"
    assert pilot.request("DELETE", "/api/workspace", headers=h, json={"confirm": "delete everything"}).status_code == 200
    assert pilot.get("/api/flags", headers=h).status_code == 401
    assert coverage(pilot, "masking")["status"] == "all_terms"


def test_curriculum_and_private_open_questions_refresh_without_disclosing_flags(pilot):
    h = auth("learner")
    staff = auth("faculty")
    goal = {"title": "Read a trial protocol", "terms": "masking placebo"}
    assert pilot.post("/api/director/objectives", headers=staff, json=goal).status_code == 201
    url = "/api/pilot/gaps"
    assert pilot.get(url, headers=staff).status_code == 403
    flag = pilot.get(make_flag(pilot, "masking privateword"), headers=h).json()
    listed = {"flag": flag, "bundle": "none"}
    assert pilot.get(url, headers=h).json()["items"] == [listed]
    active = publish(pilot)
    assert pilot.get(url, headers=h).json()["items"] == [listed]  # The list says nothing about the library.
    assert pilot.get(url, headers=auth("peer")).json() == {"items": [], "more": False}
    objectives = pilot.get("/api/director/objectives", headers=staff)
    assert "privateword" not in objectives.text
    assert objectives.json()[0]["missing"] == ["placebo"]
    assert objectives.json()[0]["status"] == "partial"
    assert pilot.get("/api/director/objectives", headers=auth("other")).json() == []
    visibility(pilot, active, "held")
    assert pilot.get("/api/director/objectives", headers=staff).json()[0]["status"] == "none"
    for i in range(21):
        make_flag(pilot, f"placebo {i}")
    first = pilot.get(url, headers=h).json()
    second = pilot.get(url + "?page=1", headers=h).json()
    assert first["more"] and len(first["items"]) == 20
    assert not second["more"] and len(second["items"]) == 2
    assert len({i["flag"]["id"] for i in first["items"] + second["items"]}) == 22


def test_hosted_map_keeps_neutral_report_areas_and_skips_personal_banks(pilot, monkeypatch):
    from vademecum.storage import overview, strengths

    def unexpected(*_args):
        raise AssertionError("Hosted map queried a personal bank")

    monkeypatch.setattr(overview, "topic_clusters", unexpected)
    monkeypatch.setattr(overview, "topic_pages", unexpected)
    monkeypatch.setattr(overview, "bank_summary", unexpected)
    monkeypatch.setattr(strengths, "_personal_history", unexpected)
    h = auth("learner")
    report = {"report": "Practice exam", "line": "Methods at benchmark", "topic": "Methods", "standing": "at"}
    assert pilot.post("/api/pilot/report-areas", headers=h, json=report).status_code == 201
    data = pilot.get("/api/improvement-map", headers=h).json()
    assert "bank" not in data and "pages" not in data
    assert data["report_areas"][0]["standing"] == "at" and data["topics"] == []
    finder = pilot.get("/api/improvement-map/strengths", headers=h).json()
    assert finder["topic_count"] == 1
    topic = finder["specialties"][0]["topics"][0]
    assert topic["score"] == 0 and topic["learner"] is None
    assert finder["specialties"][0]["weak"] == finder["specialties"][0]["strong"] == 0


def test_the_map_places_a_report_area_by_its_name_as_the_finder_does(pilot):
    h = auth("learner")
    for topic in ("Nephrology", "Methods"):
        report = {"report": "Practice exam", "line": topic + " above benchmark", "topic": topic, "standing": "above"}
        assert pilot.post("/api/pilot/report-areas", headers=h, json=report).status_code == 201
    areas = pilot.get("/api/improvement-map", headers=h).json()["report_areas"]
    found = [t for group in pilot.get("/api/improvement-map/strengths", headers=h).json()["specialties"] for t in group["topics"]]
    for shown in (areas, found):
        assert {a["topic"]: a["specialty_id"] for a in shown} == {"Nephrology": "nephrology", "Methods": None}


def test_reported_areas_are_private_and_scores_and_practice_never_create_weaknesses(pilot):
    h = auth("learner")
    finder = "/api/improvement-map/strengths"
    area = {"report": "Practice exam", "line": "Trial design below benchmark", "topic": "Trial design", "standing": "below"}
    path = "/api/pilot/report-areas"
    assert pilot.post("/api/board-scores", headers=h, json={"exam_name": "ITE"}).status_code == 409
    data = {"exam_name": "ITE", "score_value": 24, "taken_on": "2026-05-12"}
    assert pilot.post("/api/board-scores", headers=h, json=data).status_code == 201
    assert pilot.get(finder, headers=h).json()["topic_count"] == 0
    assert pilot.post(path, headers=h, json={**area, "topic": "other"}).status_code == 409
    assert pilot.post(path, headers=auth("faculty"), json=area).status_code == 403
    recorded = pilot.post(path, headers=h, json=area)
    assert recorded.status_code == 201
    assert pilot.post(path, headers=h, json=area).status_code == 409
    assert pilot.get("/api/flags", headers=h).json() == []
    assert pilot.get(finder, headers=h).json()["topic_count"] == 1
    assert pilot.get(finder, headers=auth("peer")).json()["topic_count"] == 0
    assert pilot.get("/api/board-scores", headers=auth("peer")).json() == []
    report_url = path + "/" + recorded.json()["id"]
    assert pilot.delete(report_url, headers=auth("peer")).status_code == 404
    assert pilot.delete(report_url, headers=h).status_code == 204
    assert pilot.get(finder, headers=h).json()["topic_count"] == 0
    assert "benchmark" not in pilot.get("/api/workspace/export", headers=h).text
    flag_id = make_flag(pilot).rpartition("/")[2]
    assert pilot.post("/api/gap-sessions", headers=h, json={"flag_id": flag_id, "mode": "flashcard"}).status_code == 404
    assert pilot.get("/api/learning-events", headers=h).json() == []


def test_previews_require_director_and_never_create_a_document(pilot):
    path = "/api/director/extract"
    file = {"file": ("private-title.txt", b"Use a prediction journal.", "text/plain")}
    assert pilot.post(path, headers=auth("learner"), files=file).status_code == 403
    response = pilot.post(path, headers=auth("faculty"), files=file)
    assert response.status_code == 200
    assert response.json()["chunks"][0]["body"] == "Use a prediction journal."
    assert "private-title" not in response.text
    for name, payload in (("slides.pptx", b"rejected"), ("photo.png", b"rejected"), ("unknown.bin", b"test"), ("empty.txt", b" "), ("broken.pdf", b"%PDF-1.4\n")):
        failure = pilot.post(path, headers=auth("faculty"), files={"file": (name, payload)})
        assert failure.status_code == 409
        assert name not in failure.text
    assert pilot.get("/api/director/sources", headers=auth("faculty")).json() == []
    assert pilot.app.state.workspaces.known() == []


def test_no_personal_build_jobs_and_no_literature_after_access_ends(tmp_path):
    from fake_model import FakeProvider

    settings = Settings(data_dir=tmp_path / "data", model_provider="host", tenancy="multi",
                        pilot_enabled=True, literature_enabled=True)
    provider = FakeProvider()
    resolver = StaticResolver({"learner-token": "private_learner"})
    app = create_app(settings, token_resolver=resolver, provider_factory=lambda: provider)
    with TestClient(app, base_url=LOCAL_ORIGIN) as client:
        h = auth("learner")
        with closing(connect(app.state.common_database_path)) as db:
            membership.create_site(db, "east", "East")
            membership.enroll(db, account="private_learner", site_id="east", role="resident",
                              through=datetime.now(UTC).date() + timedelta(days=2))
            assert client.post("/api/literature/topics", json={"label": "Study", "query": "study design"}, headers=h).status_code == 201
            workspace = client.portal.call(app.state.workspaces.get, "private_learner")
            assert app.state.model_bridge is None and workspace.build_service is None and workspace.host_turns is None
            assert not workspace.source_dir.exists()
            assert workspace.watcher._run_cycle("manual", None)["status"] == "ok"
            assert provider.queries == ["study design"]
            membership.set_status(db, site_id="east", account="private_learner", status="graduated")
            assert workspace.watcher._run_cycle("manual", None)["status"] == "off"
            assert provider.queries == ["study design"]

def test_the_desk_learns_which_optional_parts_work_here(pilot, monkeypatch):
    settings = pilot.app.state.settings
    known = lambda: {name: pilot.get("/api/pilot/access", headers=auth("learner")).json()[name] for name in ("literature", "review_topics")}
    assert known() == {"literature": False, "review_topics": False}
    monkeypatch.setattr(settings, "literature_enabled", True)
    assert known() == {"literature": True, "review_topics": False}
    monkeypatch.setattr(settings, "review_topics_enabled", True)
    assert known() == {"literature": True, "review_topics": True}


def test_the_weekly_topics_are_off_until_a_program_turns_them_on(pilot):
    url, choice = "/api/pilot/review-topics", {"topic": "Evidence appraisal"}
    assert Settings.model_fields["review_topics_enabled"].default is False
    for reply in (pilot.get(url, headers=auth("learner")), pilot.post(url, headers=auth("learner"), json=choice)):
        assert reply.status_code == 404 and reply.json()["error"]["message"] == "Your program does not use the weekly topics."
    # Nobody else learns more than before.
    assert pilot.get(url).status_code == 401
    assert pilot.get(url, headers=auth("faculty")).status_code == 403
    assert pilot.get(url, headers=auth("unassigned")).status_code == 403


def test_group_topics_require_a_real_review_explicit_choice_and_browser(pilot, monkeypatch):
    from datetime import datetime, time

    from vademecum import review_topics

    monkeypatch.setattr(pilot.app.state.settings, "review_topics_enabled", True)
    url = "/api/pilot/review-topics"
    h = auth("learner")
    choice = {"topic": "Evidence appraisal"}
    assert pilot.get(url).status_code == 401
    assert pilot.get(url, headers=auth("faculty")).status_code == 403
    assert pilot.post(url, headers=auth("faculty"), json=choice).status_code == 403
    assert pilot.post(url, headers=h, json=choice).status_code == 409
    publish(pilot)
    question = make_flag(pilot, "Masking", topic="Private label")
    ready_bundle(pilot, question)
    assert pilot.post(url, headers=h, json=choice).status_code == 409  # Reading alone is not a review.
    assert pilot.post(question + "/clear", headers=h, json={}).json()["cleared"]
    response = pilot.get(url, headers=h)
    assert response.json() == {"topics": [], "shared": False, "choices": list(review_topics.TOPICS), "demo": False}
    for body in ({"topic": "flagword"}, {**choice, "site": "south_internal"}, {**choice, "question": "flagword"}):
        denied = pilot.post(url, headers=h, json=body)
        assert denied.status_code == 422 and "flagword" not in denied.text
    other = pilot.get(url, headers=auth("peer")).json()
    assert other == {"topics": [], "shared": False, "choices": [], "demo": False}
    with monkeypatch.context() as patch:
        patch.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
        assert pilot.get(url, headers=h).status_code == 403
        assert pilot.post(url, headers=h, json=choice).status_code == 403
    assert pilot.post(url, headers=h, json=choice).status_code == 204
    assert pilot.post(url, headers=h, json={"topic": "Geriatrics"}).status_code == 204
    assert pilot.get(url, headers=h).json() == {"topics": [], "shared": True, "choices": [], "demo": False}
    assert pilot.get(url, headers=auth("peer")).json() == other

    board = pilot.app.state.review_topics
    today = review_topics.now().date()
    for j in range(11):
        board.contribute("north_internal", f"synthetic-{j}", "Evidence appraisal" if j < 4 else "Cardiology", today)
    later = review_topics.week_start(today) + timedelta(days=8)
    monkeypatch.setattr(review_topics, "now", lambda: datetime.combine(later, time.min, tzinfo=UTC))
    previous = pilot.get(url, headers=auth("peer"))
    assert previous.json() == {
        "topics": ["Cardiology", "Evidence appraisal"], "shared": False, "choices": [], "demo": False,
    }
    assert pilot.get(url, headers=auth("guest")).json() == other
    assert pilot.post(url, headers=h, json=choice).status_code == 409
    assert len(pilot.get("/api/flags", headers=h).json()) == 1
    assert pilot.get("/api/flags", headers=auth("peer")).json() == []


def test_closed_topic_groups_have_a_delay_a_complement_and_no_live_counts():
    from concurrent.futures import ThreadPoolExecutor

    from vademecum.review_topics import ReviewTopics

    board = ReviewTopics()
    first = date(2026, 12, 21)
    day = lambda n: first + timedelta(days=n)
    for site, a, b, c in (("few", 6, 5, 0), ("unanimous", 15, 0, 0), ("dominant", 12, 4, 0), ("eligible", 5, 5, 2)):
        for i, name in enumerate(["Geriatrics"] * a + ["Cardiology"] * b + ["Neurology"] * c):
            assert board.contribute(site, f"user{i}", name, first)
    with ThreadPoolExecutor(max_workers=8) as pool:
        votes = pool.map(lambda _: board.contribute("concurrent", "one", "Geriatrics", first), range(32))
        assert sum(votes) == 1
    with pytest.raises(ValueError):
        board.contribute("eligible", "other", "Private question", first)
    assert board.read("eligible", "user1", day(6)) == ([], True)
    assert board.read("eligible", "user1", day(7)) == ([], False)
    for site in ("few", "unanimous", "dominant", "concurrent"):
        assert board.read(site, "viewer", day(8)) == ([], False)
    expected = ["Cardiology", "Geriatrics"]
    assert board.read("eligible", "viewer", day(8)) == (expected, False)
    assert board.contribute("eligible", "viewer", "Neurology", day(9))
    assert board.read("eligible", "viewer", day(14)) == (expected, False)
    assert board.read("eligible", "viewer", day(15)) == ([], False)

def test_director_held_search_is_distinct_from_published_coverage(pilot):
    staged = stage(pilot)
    path = "/api/director/held-search"
    query = {"terms": "allocation masking"}
    for who in ("learner", "peer", "guest"):
        assert pilot.post(path, headers=auth(who), json=query).status_code == 403
    assert pilot.post(path, headers=auth("other"), json=query).json() == {"items": [], "more": False}
    result = pilot.post(path, headers=auth("faculty"), json=query).json()
    assert result["items"] == [{
        "id": staged["id"], "title": staged["title"], "version": 1, "chunk_index": 0,
        "locator": "Page 4", "excerpt": DRAFT["chunks"][0]["body"],
    }]
    assert not result["more"]
    for terms in ("allocation absent", 'masking "OR" exclamation'):
        assert not pilot.post(path, headers=auth("faculty"), json={"terms": terms}).json()["items"]
    assert pilot.post(path, headers=auth("faculty"), json={"terms": "the"}).status_code == 409
    assert coverage(pilot, query["terms"])["status"] == "none"
    visibility(pilot, staged, "active")
    assert not pilot.post(path, headers=auth("faculty"), json=query).json()["items"]
    assert coverage(pilot, query["terms"])["status"] == "all_terms"


def test_held_search_ranks_the_subject_before_the_result_limit(pilot):
    path = "/api/director/held-search"
    for index in range(16):
        stage(pilot, title=f"A related topic {index:02}")
    direct = stage(pilot, title="Masking")
    companion = stage(pilot, title="Masking · Allocation")
    # Title matches still need the required words in a single held passage.
    stage(pilot, title="Masking · Other", chunks=[{"locator": "One", "body": "Allocation only."}])
    result = pilot.post(path, headers=auth("faculty"), json={"terms": "  MASKING "}).json()
    assert result["more"] and len(result["items"]) == 15
    assert [item["id"] for item in result["items"][:2]] == [direct["id"], companion["id"]]
    assert result["items"][2]["title"] == "A related topic 00"
    assert coverage(pilot, "masking")["status"] == "none"


def test_study_note_permissions_citations_and_revisions_are_site_scoped(pilot):
    from vademecum.ingest.study_notes import Note
    from vademecum.storage import study_notes

    with closing(connect(pilot.app.state.common_database_path)) as db:
        note = Note("Evidence", "Methods", [
            ("Introduction", "Practice masking before the exercise."),
            ("Examples", "Archived diagram about assignment."),
            ("Recap", "Uncredited summary of assignment."),
        ], [(0, 1, "Director citation, page 1"), (1, 1, "Lecture.pptx, slide 1")])
        study_notes.stage(db, "north_internal", note, digest="a"*64, size=32,
                          license="public_domain", attribution="Fictional", rights_confirmed=True)
    director = auth("faculty")
    source = pilot.get("/api/director/sources", headers=director).json()[0]
    path = "/api/director/sources/" + source["id"]
    assert pilot.get(path, headers=auth("other")).status_code == 404
    assert pilot.get(path, headers=auth("learner")).status_code == 403
    for url in ("/api/director/figures/example", "/api/director/unlinked-figures"):
        for role in ("learner", "faculty"):
            assert pilot.get(url, headers=auth(role)).status_code == 404
    assert pilot.get(path, headers=director).json()["credits"][0]["credit"] == "Director citation, page 1"
    visibility(pilot, source, "active", expected=409)
    bad = pilot.patch(path, headers=director, json={"status": "active", "revision": 1, "review_confirmed": 1})
    assert bad.status_code == 422
    active = pilot.patch(path, headers=director, json={"status": "active", "revision": 1,
                                                      "review_confirmed": True}).json()
    assert active["eligible"] == [0] and "figures" not in active
    assert coverage(pilot, "assignment")["status"] == "none"
    # Only the fully cited section can reach a build, and its citation stays behind.
    sent = start(pilot, make_flag(pilot, "masking")).json()
    assert [item["text"] for item in sent["sources"]] == ["Practice masking before the exercise."]
    assert "Director citation" not in str(sent) and "Lecture.pptx" not in str(sent)
    assert start(pilot, make_flag(pilot, "assignment", topic=None)).json()["sources"] == []
    replacement = stage(pilot, title=source["title"], replaces_id=source["id"])
    assert replacement["study_area"] == "Methods" and not replacement["rights_confirmed_at"]
    visibility(pilot, replacement, "active", expected=409)


def test_short_and_full_names_reach_the_same_source_within_one_site(pilot):
    doc = publish(pilot, title="Methods and terms",
                  chunks=[{"locator": "Section", "body": "Diabetic ketoacidosis is a topic in this course."}])
    def found(text, actor="learner"):
        return [item["title"] for item in start(pilot, make_flag(pilot, text, None, actor), actor).json().get("sources", [])]

    for text in ("What is DKA?", "diabetic ketoacidosis", "Diabetic Ketoacidoses", "explain D.K.A."[:7] + " DKA"):
        assert found(text) == [doc["title"]], text
    assert found("DK") == [] and found("hyperosmolar state") == []
    assert found("DKA", "guest") == []
    visibility(pilot, doc, "held")
    assert found("What is DKA?") == []


@pytest.mark.parametrize("sql", [
    "UPDATE knowledge_chunks SET body='Changed text'",
    "UPDATE knowledge_chunks SET locator='Changed location'",
    "UPDATE knowledge_documents SET rights_confirmed_at=NULL",
    "UPDATE knowledge_documents SET attribution=''",
    "UPDATE knowledge_documents SET title='Another title'",
])
def test_corrupt_or_unlicensed_material_fails_closed(pilot, sql):
    publish(pilot)
    shown, building, untouched = (make_flag(pilot, "Masking", topic) for topic in ("One", "Two", "Three"))
    ready_bundle(pilot, shown)
    pending = start(pilot, building).json()
    with closing(connect(pilot.app.state.common_database_path)) as db:
        db.execute(sql)
    assert read(pilot, shown) == {"status": "outdated"}
    assert submit(pilot, building, answer(pending)).json()["error"]["code"] == "material_changed"
    assert start(pilot, untouched).json()["sources"] == []


def test_director_can_preview_an_independent_topic_without_exposing_candidates(pilot):
    path = "/api/director/study-context"
    text = "Diabetic ketoacidosis is covered here. The other topic is masking."
    doc = stage(pilot, title="Class exercises", chunks=[{"locator": "Unit 2", "body": text}])
    exercise = {"terms": "What is DKA?"}
    empty = {"sources": []}

    def preview(role="faculty", query=exercise):
        return pilot.post(path, headers=auth(role), json=query)

    assert preview("learner").status_code == 403
    assert preview(query={**exercise, "flag_id": "hidden"}).status_code == 422
    assert preview(query={"terms": " ".join(f"context{n}" for n in range(13))}).status_code == 409
    assert preview().json() == empty
    doc = visibility(pilot, doc, "active")
    assert doc["eligible_count"] == 1
    assert preview("other").json() == empty
    assert preview().json() == {
        "sources": [{"document_id": doc["id"], "title": doc["title"], "version": 1,
                     "chunk_index": 0, "locator": "Unit 2"}],
    }
    assert preview(query={"terms": "hyperkalemia"}).json() == empty
    assert preview(query={"terms": "diabetic ketoacidosis"}).json() == preview().json()
    assert preview(query={"terms": "masking"}).json() == preview().json()
    assert text not in preview().text
    assert pilot.app.state.workspaces.known() == []
    visibility(pilot, doc, "held")
    assert preview().json() == empty


def test_a_changed_number_or_sign_is_a_different_question(pilot):
    publish(pilot, title="Measurement <30",
            chunks=[{"locator": "Units", "body": "Compare a measurement of 30 with its neighbors in this exercise."}])
    h = auth("learner")
    flag = make_flag(pilot, "measurement <30", topic=None)
    for text in ("measurement >30", "measurement 30", "measurement ≥30", "measurement -30"):
        pilot.patch(flag, headers=h, json={"text": "measurement <30"})
        ready_bundle(pilot, flag)
        assert pilot.patch(flag, headers=h, json={"text": text}).status_code == 200
        assert read(pilot, flag) == {"status": "none"}, text


def test_incomplete_legacy_citations_block_the_section_and_changed_citations_void_bundles(pilot):
    from vademecum.ingest.study_notes import Note
    from vademecum.storage import study_notes

    with closing(connect(pilot.app.state.common_database_path)) as db:
        note = Note("Methods", "Research", [
            ("Summary", "A paragraph with masking.\n\nNo reference here."),
            ("Complete", "Use masking during assessment.\n\nRecord outcomes."),
            ("Mixed", "Class discussion of masking.\n\nAnother classroom example."),
        ], [(0, 1, "Book, p. 7"), (1, 1, "Text, p. 2"), (1, 2, "Text, p. 3"),
            (2, 1, "Text, p. 3"), (2, 2, "Slides.pptm, slide 1")])
        study_notes.stage(db, "north_internal", note, digest="9"*64, size=32,
                          license="public_domain", attribution="Fictional", rights_confirmed=True)
        director = auth("faculty")
        doc, = pilot.get("/api/director/sources", headers=director).json()
        path = "/api/director/sources/" + doc["id"]
        active = pilot.patch(path, headers=director, json={"status": "active", "revision": 1,
                                                           "review_confirmed": True}).json()
        assert active["eligible"] == [1] and active["eligible_count"] == 1
        flag = make_flag(pilot, "masking")
        sent = ready_bundle(pilot, flag)
        assert [item["text"] for item in sent["sources"]] == ["Use masking during assessment.\n\nRecord outcomes."]
        db.execute("UPDATE study_credits SET credit='Slides.pptm, slide 2' WHERE chunk_index=1")
        assert read(pilot, flag) == {"status": "outdated"} and start(pilot, flag).json()["sources"] == []
        db.execute("UPDATE study_credits SET credit='Text, p. 2' WHERE chunk_index=1")
        assert read(pilot, flag)["status"] == "ready"
        db.execute("UPDATE knowledge_documents SET title='Changed title'")
        assert pilot.post("/api/director/study-context", headers=director, json={"terms": "masking"}).json()["sources"] == []


def test_revising_legacy_text_cannot_release_excluded_passages_or_lose_their_history(pilot):
    from vademecum.ingest.study_notes import Note
    from vademecum.storage import curriculum, study_notes

    with closing(connect(pilot.app.state.common_database_path)) as db:
        for number, (name, credits) in enumerate((
            ("Methods", [(0, 1, "Book, p. 2"), (1, 1, "Lecture slides")]),
            ("Statistics", [(0, 1, "Handbook 2024")]),
            ("Atlas", [(0, 1, "Illustration 2")]),
            ("Scan", [(0, 1, "Book.pdf, page 7 (OCR)")]),
            ("Uncited", []),
        )):
            title_credit = name in ("Statistics", "Atlas", "Scan")
            first = f"{name}\n\nThe opening paragraph." if title_credit else "The opening paragraph."
            note = Note(name, "Design", [
                ("One", first), ("Two", "Allocation examples."), ("Three", "The closing paragraph."),
            ], credits)
            study_notes.stage(db, "north_internal", note, digest=f"{number + 1:064x}", size=32,
                              license="public_domain", attribution="Fictional", rights_confirmed=True)
            original = next(d for d in curriculum.documents(db, "north_internal") if d["title"] == name + " · Design")
            active = curriculum.change_status(db, "north_internal", original["id"], status="active", revision=1,
                                              review_confirmed=True)
            assert active["note_reference_list"] == title_credit
            assert active["eligible"] == {"Methods": [0], "Statistics": [0, 1, 2]}.get(name, [])
            # A changed location, order or type cannot drop a media credit or give a new paragraph the title's list.
            next_version = stage(pilot, title=active["title"], replaces_id=active["id"], source_kind="review", chunks=[
                {"locator": "Moved", "body": "Allocation examples."},
                {"locator": "Opening", "body": first},
                {"locator": "Edited", "body": "An edited closing paragraph."},
            ])
            second = curriculum.change_status(db, "north_internal", next_version["id"], status="active", revision=1,
                                              review_confirmed=True)
            assert not second["note_reference_list"]
            assert second["eligible"] == {"Methods": [1], "Statistics": [0, 1]}.get(name, [])
            if name == "Methods":
                assert second["credits"][0] == {"chunk_index": 0, "paragraph": 1, "credit": "Lecture slides"}
            assert curriculum.document(db, "north_internal", original["id"])["credits"] == active["credits"]
            # A completely rewritten legacy note does not become a credit-free, unrestricted document.
            revised = stage(pilot, title=active["title"], replaces_id=second["id"], source_kind="other")
            third = curriculum.change_status(db, "north_internal", revised["id"], status="active", revision=1,
                                             review_confirmed=True)
            assert not third["credits"] and third["eligible"] == []


def test_a_quote_cannot_join_two_paragraphs_that_were_sent_separately(pilot):
    body = "Record retention.\n\nExplain how missing observations were handled."
    publish(pilot, title="Follow-up", chunks=[{"locator": "Exercise", "body": body}])
    flag = make_flag(pilot, "retention", topic=None)
    pending = start(pilot, flag).json()
    changed = answer(pending)
    changed["explanation"][0]["quote"] = " ".join(body.split())
    assert submit(pilot, flag, changed).json()["error"]["code"] == "quote_not_found"
    assert submit(pilot, flag, answer(pending)).json()["status"] == "needs_check"


def test_a_long_section_yields_a_whole_excerpt_for_the_question_and_the_same_one_at_review(pilot):
    opening = "Allocation is concealed before enrollment. " * 130
    last = "Follow-up includes a retention analysis. " * 27
    body = opening.strip() + "\n\n" + last.strip()
    assert 6000 < len(body) < 12000
    doc = publish(pilot, title="Study methods", chunks=[{"locator": "A chapter", "body": body}])
    left = start(pilot, make_flag(pilot, "allocation", topic=None)).json()["sources"]
    assert left == [{"title": "Study methods", "handle": "E1", "text": opening.strip()}]
    flag = make_flag(pilot, "retention analysis", topic=None)
    pending = start(pilot, flag).json()
    assert pending["sources"] == [{"title": "Study methods", "handle": "E1", "text": last.strip()}]
    bad = answer(pending)
    bad["explanation"][0]["quote"] = "Allocation is concealed before enrollment."
    assert submit(pilot, flag, bad).json()["error"]["code"] == "quote_not_found"
    assert submit(pilot, flag, answer(pending)).json()["status"] == "needs_check"
    check = pilot.post(flag + "/bundle/check/start", headers=auth("learner"), json={}).json()
    assert check["sources"] == pending["sources"]
    done = pilot.post(flag + "/bundle/check", headers=auth("learner"),
                      json={"turn": check["turn"], "corrections": [], "missing": []})
    assert done.json()["status"] == "ready"
    visibility(pilot, doc, "held")
    assert read(pilot, flag) == {"status": "outdated"}


def test_a_reference_list_on_the_title_line_covers_the_whole_note(pilot):
    from vademecum.ingest.study_notes import Note
    from vademecum.storage import study_notes

    director = auth("faculty")
    made = iter(range(1, 100))

    def eligible(name, first, credit, more=(), paragraph=1):
        """A note of three sections, cited on its first paragraph and wherever `more` says, once activated.

        The earlier import stored a teaching note this way: the title alone as the first paragraph.
        """
        with closing(connect(pilot.app.state.common_database_path)) as db:
            note = Note(name, "Methods", [
                ("Teaching summary", f"{first}\n\nAllocation is concealed before masking."),
                ("Key points", "Masking protects the assessment.\n\nReport who was masked."),
                ("Pitfalls", "Unmasking is rarely reported."),
            ], [(0, paragraph, credit), *more])
            study_notes.stage(db, "north_internal", note, digest=f"{next(made):064x}", size=32,
                              license="public_domain", attribution="Fictional", rights_confirmed=True)
        doc, = (d for d in pilot.get("/api/director/sources", headers=director).json() if d["title"] == f"{name} · Methods")
        return pilot.patch("/api/director/sources/" + doc["id"], headers=director,
                           json={"status": "active", "revision": 1, "review_confirmed": True}).json()["eligible"]

    # The first paragraph is the title itself, so its citation is the note's own reference list.
    assert eligible("Trial masking", "Trial masking", "- [Society statement 2024]\n- [Methods handbook]") == [0, 1, 2]
    assert eligible("Masked trials · Design", "Masked trials", "[Society statement 2024]") == [0, 1, 2]
    # A prefix without the category separator or a credit on paragraph two is not the title-line list.
    assert eligible("Allocation methods", "Allocation", "Handbook 2024") == []
    assert eligible("Enrollment", "Enrollment", "Handbook", paragraph=2) == []
    # Each explicit media indicator in the list keeps the whole note out.

    for number, media in enumerate((
            "[Society statement 2024], [Lecture.pptx, slide 3]", "figure.png, image (OCR)",
            "- [Society statement 2024]\n- [Grand rounds.key]", "[Society statement 2024], [Cardiology PowerPoint]",
            "[Noon conference slides 2023]", "[Handbook]\nSlide 4 of the noon lecture", "[Lecture (slide 3)]",
            "[Atlas.bmp]", "[Template.potx]", "[Scan.pdf, image 4]", "[Slide deck, Dr. A]", "[Journal, Figure 2]",
            "[Grand Rounds Presentation 2023]", "[Speaker notes]", "[Clinical photographs, 3rd ed.]", "[scan.heif]",
            "GrepMed", "Fig. 3", "Figs 2 and 3", "Clinical photo", "Power Point", "Deck", "Keynote", "Lecture",
            "Infographic", "Screenshot", "Diagram", "Illustration", "Grand rounds", "Poster", "OCR", "Picture",
            "Conference PPT", "slides", "Presentation", "PowerPoint", "Speaker notes", "Atlas.pptx", "x.ppsx", "x.odp",
            "x.key", "x.png", "x.jpg", "x.jpeg", "x.webp", "x.gif", "x.tiff", "x.svg", "x.heic", "x.bmp", "x.avif",
            "x.sldx", "x.mp4", "[Handbook] and [Image 3]", "Journal, FIGURE 3", "[Book] and [Figure 1]")):
        assert eligible(f"Media {number}", f"Media {number}", media) == [], media
    # A list covers a note only when it is everything the note cites. Beside other citations each section answers for itself.
    assert eligible("Mixed", "Mixed", "[Book]", [(1, 1, "L.pptx, slide 1"), (1, 2, "L.pptx, slide 2")]) == []
    assert eligible("Partly", "Partly", "[Book]", [(1, 1, "Text, p. 2")]) == []
    assert eligible("Each", "Each", "[Book]", [(0, 2, "Text, p. 1"), (2, 1, "Text, p. 9")]) == [0, 2]
    # A citation on an ordinary first paragraph still covers that paragraph alone, and marks are not a citation.
    assert eligible("Plain masking", "Plain masking is described here.", "Book, p. 7") == []
    assert eligible("Cased masking", "cased masking", "Book, p. 7") == []
    for number, blank in enumerate(("\n", "\t", "\u00a0", "-", "[]", "?")):
        assert eligible(f"Blank {number}", f"Blank {number}", blank) == [], repr(blank)
    assert eligible("", "", "[Book]") == []
    sent = start(pilot, make_flag(pilot, "masking", topic=None)).json()
    assert {item["title"] for item in sent["sources"]} == {"Trial masking · Methods", "Masked trials · Design · Methods", "Each · Methods"}
    assert "Masking protects the assessment.\n\nReport who was masked." in [item["text"] for item in sent["sources"]]
    assert "Society statement" not in str(sent) and "handbook" not in str(sent)
    assert eligible("Study design", "Study design", "[Insights into Imaging], [https://example.invalid/guide]") == [0, 1, 2]
    assert eligible("Page recognition", "Intro", "Text", [(0, 2, "Book.pdf, page 7 (OCR)")]) == [0]
    assert eligible("Bad recognition", "Intro", "Text", [(0, 2, "Book.pdf, page unknown (OCR)")]) == []
    assert eligible("Scanned list", "Scanned list", "Book.pdf, page 7 (OCR)") == []
    assert eligible("Plain citation", "Intro", "GrepMed", [(0, 2, "Book, page 7")]) == []
    assert eligible("Missing citation", "Intro", "[]", [(0, 2, "Book, page 7")]) == []


@pytest.mark.parametrize("content", [
    "The old slides are on https://example.invalid/lecture.pptm",
    "![not permitted](../_figures/sample.svg)", "The old notes are at /api/director/sources/abc",
    "Please open <img src='image'> for this example.", "Slide 42\nHere are the hidden notes.",
])
@pytest.mark.parametrize("part", ["explanation", "flashcards", "podcast_script"])
def test_a_bundle_cannot_carry_media_or_library_links(pilot, part, content):
    publish(pilot)
    flag = make_flag(pilot, "Masking")
    payload = answer(start(pilot, flag).json())
    payload[part][-1]["back" if part == "flashcards" else "text"] = content
    refused = submit(pilot, flag, payload)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "plain_text"
    assert content not in refused.text and read(pilot, flag) == {"status": "none"}


@pytest.mark.parametrize("field,value", [
    ("title", "Read course.pptx"), ("terms", "Slide # 8"), ("terms", "image.png"),
    ("title", "Read https://example.invalid/deck"), ("title", "![photo](example)"),
])
def test_program_goals_cannot_publish_media_or_links_into_a_plan(pilot, field, value):
    from vademecum.storage import curriculum

    data = {"title": "Design", "terms": "masking", field: value}
    response = pilot.post("/api/director/objectives", headers=auth("faculty"), json=data)
    assert response.status_code == 422 and value not in response.text
    with closing(connect(pilot.app.state.common_database_path)) as db:
        curriculum.add_objective(db, "north_internal", **data)
    assert pilot.get("/api/learning-plan", headers=auth("learner")).json()["items"] == []
    assert pilot.get("/api/director/objectives", headers=auth("faculty")).json()[0][field] == value


def test_the_gap_list_schema_forbids_source_fields():
    from pydantic import ValidationError
    from vademecum.api.routes_pilot import GapPage

    valid = {"items": [], "more": False}
    GapPage.model_validate(valid)
    for key in ("document_id", "candidates", "title", "locator", "body", "attribution", "figure"):
        with pytest.raises(ValidationError):
            GapPage.model_validate({**valid, key: "source data"})


def test_topic_ranking_prefers_a_specific_heading_and_ignores_appended_specialties(pilot):
    for index in range(6):
        visibility(pilot, stage(pilot, title=f"A collection {index}",
                                chunks=[{"locator": "Overview", "body": "A passing mention of outcome measures."}]),
                   "active")
    source = visibility(pilot, stage(pilot, title="Workshop · Research",
                                    chunks=[{"locator": "Selecting outcome measures in practice",
                                             "body": "Discuss reproducibility in a group. " * 8}]), "active")
    assert coverage(pilot, "outcome measures")["passages"][0]["document_id"] == source["id"]
    assert coverage(pilot, "Research")["status"] == "none"
    assert coverage(pilot, "Research reproducibility")["status"] == "partial"
    assert coverage(pilot, "Workshop reproducibility")["status"] == "all_terms"
    path = "/api/director/study-context"
    preview = pilot.post(path, headers=auth("faculty"), json={"terms": "outcome measures"}).json()
    assert preview["sources"][0]["document_id"] == source["id"]
    # The appended specialty counts for nothing. The word the section itself uses still finds it.
    for terms, found in (("Research", 0), ("Research reproducibility", 1), ("Research unlisted", 0)):
        assert len(pilot.post(path, headers=auth("faculty"), json={"terms": terms}).json()["sources"]) == found


def test_search_matches_accents_and_never_combines_sections(pilot):
    source = publish(pilot, title="Course exercises", chunks=[
        {"locator": "Guidance on résumé preparation", "body": "Consider carefully which details belong here."},
        {"locator": "Measurement", "body": "Measurement examples for the class."},
    ])
    assert coverage(pilot, "resume")["passages"][0]["document_id"] == source["id"]
    path = "/api/director/study-context"
    result = pilot.post(path, headers=auth("faculty"), json={"terms": "resume preparation"}).json()
    assert result["sources"][0]["chunk_index"] == 0
    for text in ("résumé preparation", "resume preparation"):
        sent = start(pilot, make_flag(pilot, text, topic=None)).json()
        assert [item["text"] for item in sent["sources"]] == ["Consider carefully which details belong here."]
    # Each section is offered on its own. One passage never answers for another.
    assert coverage(pilot, "résumé measurement")["status"] == "partial"
