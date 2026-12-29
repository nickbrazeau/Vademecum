"""One explicit open question, one durable request in the resident's own workspace."""

import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch

from hosted import answer, auth, check, make_flag, publish, read, submit, visibility
from hosted import pilot as pilot_fixture  # noqa: F401
from vademecum.db import connect
from vademecum.storage import bundle_requests, flags, gap_material
from vademecum.storage.sources import ConflictError
from vademecum.tenancy import prepare_workspace_database

BASE = "/api/pilot/bundle-requests/"
LOOK = ["masking", "allocation", "randomization", "trial", "group"]
ME = auth("learner")


def mine(pilot):
    file, = pilot.app.state.common_database_path.parent.glob("learners/*/vademecum.sqlite3")
    return file


def resume(pilot, ticket, actor="learner"):
    with patch.object(pilot.app.state.token_resolver, "is_desk_token", return_value=False):
        return pilot.post(BASE + "resume", json={"ticket": ticket}, headers=auth(actor))


def test_one_request_across_retries_restart_turn_expiry_and_a_separate_check(pilot):
    publish(pilot)
    path = make_flag(pilot)
    assert make_flag(pilot) == path
    saved = pilot.get(path, headers=ME).json()
    ticket = saved["bundle_request"]["ticket"]
    assert re.fullmatch(r"ask_[a-f0-9]{32}", ticket) and not saved["bundle_request"]["started"]
    assert pilot.get("/api/pilot/gaps", headers=ME).json()["items"][0]["flag"] == saved
    assert pilot.post(BASE + "offer", headers=ME, json={}).status_code == 403  # A browser cannot take the request.
    assert pilot.post(BASE + "resume", headers=ME, json={"ticket": ticket}).status_code == 403
    assert resume(pilot, ticket).json()["gap"]["text"] == saved["text"]
    db_path = mine(pilot)

    def start(_):
        response = pilot.post(path + "/bundle/start", headers=ME, json={"words": LOOK, "ticket": ticket})
        assert response.status_code == 200
        return response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(start, range(2))
    assert first == second and first["sources"] and first["status"] == "ready_to_build"
    assert read(pilot, path) == {"status": "none"}  # Receiving passages is not receiving a checked bundle.
    assert pilot.get(path, headers=ME).json()["bundle_request"]["started"]
    with closing(connect(db_path)) as db:
        assert db.execute("SELECT count(*) FROM gap_bundle_turns").fetchone()[0] == 1
        db.execute("UPDATE gap_bundle_turns SET expires_at = '2000'")
    prepare_workspace_database(db_path, pilot.app.state.settings)
    again = start(None)
    assert again["turn"] != first["turn"]
    assert submit(pilot, path, answer(first)).status_code == 409
    assert submit(pilot, path, answer(again)).json()["status"] == "needs_check"
    assert resume(pilot, ticket).json()["status"] == start(None)["status"] == "needs_check"
    assert read(pilot, path) == {"status": "needs_check"}
    assert check(pilot, path, missing=["One more illustration."]).json()["status"] == "held"
    assert resume(pilot, ticket).json()["status"] == "choose_words"
    assert submit(pilot, path, answer(start(None))).json()["status"] == "needs_check"
    assert check(pilot, path).json()["status"] == "ready"
    assert resume(pilot, ticket).status_code == 409
    assert make_flag(pilot) == path and "bundle_request" not in pilot.get(path, headers=ME).json()
    assert read(pilot, path)["status"] == "ready"
    assert pilot.post(path + "/clear", headers=ME, json={}).json()["cleared"]
    assert "bundle_request" not in pilot.patch(path, headers=ME, json={"status": "open"}).json()


def test_a_reply_arriving_during_a_retry_moves_to_the_check_without_another_build(pilot, monkeypatch):
    publish(pilot)
    path = make_flag(pilot)
    ticket = pilot.get(path, headers=ME).json()["bundle_request"]["ticket"]
    request = {"words": LOOK, "ticket": ticket}
    initial = pilot.post(path + "/bundle/start", headers=ME, json=request).json()
    search = gap_material.sources_for_words

    def while_reading(*args):
        sources = search(*args)
        assert submit(pilot, path, answer(initial)).json()["status"] == "needs_check"
        return sources

    monkeypatch.setattr(gap_material, "sources_for_words", while_reading)
    retry = pilot.post(path + "/bundle/start", headers=ME, json=request).json()
    assert retry["status"] == "needs_check" and "turn" not in retry
    assert check(pilot, path).json()["status"] == "ready"


def test_change_clear_reopen_delete_and_old_tickets(pilot):
    saved = pilot.post("/api/flags", headers=ME, json={"text": "Which comparison group?"}).json()
    path = "/api/flags/" + saved["id"]
    original = saved["bundle_request"]

    def edit(**body):
        return pilot.patch(path, headers=ME, json=body).json()

    assert edit(topic="Trial design")["bundle_request"] == original  # Just filed.
    earlier = original["ticket"]
    changed = edit(topic="Other")["bundle_request"]["ticket"]
    assert earlier != changed and resume(pilot, earlier).status_code == 409
    changed_again = edit(text="What is allocation concealment?")["bundle_request"]["ticket"]
    assert changed != changed_again and resume(pilot, changed).status_code == 409
    assert pilot.post(path + "/bundle/start", json={"words": LOOK, "ticket": changed}, headers=ME).status_code == 409
    assert pilot.post(path + "/clear", headers=ME, json={}).json()["cleared"]
    assert resume(pilot, changed_again).status_code == 409
    reopened = edit(status="open")["bundle_request"]["ticket"]
    assert reopened != changed_again and edit(status="open")["bundle_request"]["ticket"] == reopened
    assert pilot.delete(path, headers=ME).status_code == 204
    assert resume(pilot, reopened).status_code == 409
    with closing(connect(mine(pilot))) as db:
        assert not db.execute("SELECT * FROM gap_bundle_requests").fetchall()


def test_an_older_unsent_gap_is_resumable_without_sending_it_to_a_new_chat(pilot):
    assert pilot.get("/api/flags", headers=ME).json() == []
    path = mine(pilot)
    with closing(connect(path)) as db:
        old = flags.create_flag(db, text="Earlier question")
        closed = flags.create_flag(db, text="Already cleared")
        flags.update_flag(db, closed.id, status="addressed")
    prepare_workspace_database(path, pilot.app.state.settings)
    with closing(connect(path)) as db:
        assert bundle_requests.offer(db, None) is None
        ticket, = db.execute("SELECT ticket FROM gap_bundle_requests").fetchall()
    assert resume(pilot, ticket[0]).json()["id"] == old.id


def test_requests_cannot_cross_a_resident_or_site_or_name_another_gap(pilot):
    path = make_flag(pilot)
    ticket = pilot.get(path, headers=ME).json()["bundle_request"]["ticket"]
    assert resume(pilot, ticket, "faculty").status_code == 403
    assert resume(pilot, ticket, "unassigned").status_code == 403
    for actor in ("peer", "guest"):
        errors = []
        for other_ticket in (ticket, "ask_" + "f" * 32):
            reply = resume(pilot, other_ticket, actor)
            assert reply.status_code == 409
            error = reply.json()["error"]
            error.pop("correlation_id")
            errors.append(error)
        assert errors[0] == errors[1]
    other = make_flag(pilot, text="Another question")
    assert pilot.post(other + "/bundle/start", headers=ME, json={"words": LOOK, "ticket": ticket}).status_code == 409
    for body in ({"ticket": "someone's private text"}, {"ticket": ticket, "id": path}, {}):
        with patch.object(pilot.app.state.token_resolver, "is_desk_token", return_value=False):
            reply = pilot.post(BASE + "resume", headers=ME, json=body)
        assert reply.status_code == 422 and "private text" not in reply.text


def test_ticket_failure_never_leaves_a_flag_without_its_request(pilot, monkeypatch):
    # Create the workspace before simulating a failure of this particular insert.
    assert pilot.get("/api/flags", headers=ME).json() == []

    def fail(*args, **kwargs):
        raise ConflictError("unavailable", "Please try again.")

    monkeypatch.setattr(bundle_requests, "request", fail)
    assert pilot.post("/api/flags", headers=ME, json={"text": "New gap"}).status_code == 409
    assert pilot.get("/api/flags", headers=ME).json() == []


def test_a_changed_source_resumes_by_reading_again_instead_of_checking_stale_text(pilot):
    doc = publish(pilot)
    path = make_flag(pilot)
    ticket = pilot.get(path, headers=ME).json()["bundle_request"]["ticket"]
    data = pilot.post(path + "/bundle/start", headers=ME, json={"words": LOOK, "ticket": ticket}).json()
    assert submit(pilot, path, answer(data)).json()["status"] == "needs_check"
    visibility(pilot, doc, "held")
    assert resume(pilot, ticket).json()["status"] == "choose_words"
    assert "explanation" not in read(pilot, path)


def test_a_reopened_gap_requests_a_replacement_for_a_withdrawn_bundle(pilot):
    doc = publish(pilot)
    path = make_flag(pilot)
    data = pilot.post(path + "/bundle/start", headers=ME, json={"words": LOOK}).json()
    assert submit(pilot, path, answer(data)).json()["status"] == "needs_check"
    assert check(pilot, path).json()["status"] == "ready"
    assert pilot.post(path + "/clear", headers=ME, json={}).json()["cleared"]
    visibility(pilot, doc, "held")
    reopened = pilot.patch(path, headers=ME, json={"status": "open"}).json()
    assert reopened["bundle_request"]["pickup"] and read(pilot, path) == {"status": "outdated"}
    assert resume(pilot, reopened["bundle_request"]["ticket"]).json()["status"] == "choose_words"
