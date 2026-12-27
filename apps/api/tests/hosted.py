"""Shared pieces for the hosted-profile tests: two programs, made-up people, no model and no network."""

from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest
from conftest import LOCAL_ORIGIN, refusing_factory
from fastapi.testclient import TestClient
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.db import connect
from vademecum.storage import membership
from vademecum.tenancy import TOKEN_HEADER, StaticResolver

NAMES = ("faculty", "learner", "peer", "guest", "other", "unassigned")
DRAFT = {
    "title": "Journal club methods", "source_kind": "note", "license": "institution_owned",
    "attribution": "Teaching team, edition 1", "rights_confirmed": True,
    "chunks": [{"locator": "Page 4", "body": "Compare allocation concealment with masking."}],
}


def auth(name):
    return {TOKEN_HEADER: f"{name}-token"}


def hosted_app(root, *, questions=False, **changes):
    settings = Settings(
        data_dir=root, host="127.0.0.1", port=8765, model_provider="host",
        tenancy="multi", pilot_enabled=True, literature_enabled=False, questions_enabled=questions,
    )
    resolver = StaticResolver({f"{name}-token": f"private_{name}" for name in NAMES})
    return create_app(settings, transport_factory=refusing_factory(), token_resolver=resolver, **changes)


def enroll_everyone(app):
    """North has a director and two residents. South has one of each."""
    with closing(connect(app.state.common_database_path)) as db:
        membership.create_site(db, "north_internal", "North")
        membership.create_site(db, "south_internal", "South")
        for name in NAMES[:-1]:
            membership.enroll(
                db, account=f"private_{name}",
                site_id="south_internal" if name in {"other", "guest"} else "north_internal",
                role="director" if name in {"faculty", "other"} else "resident",
                through=datetime.now(UTC).date() + timedelta(days=30),
            )


@pytest.fixture(name="pilot")
def pilot(tmp_path):
    app = hosted_app(tmp_path / "pilot")
    with TestClient(app, base_url=LOCAL_ORIGIN) as client:
        enroll_everyone(app)
        yield client


@pytest.fixture(name="asking")
def asking(tmp_path):
    """The same two programs with practice questions switched on (ADR 0052)."""
    app = hosted_app(tmp_path / "pilot", questions=True)
    with TestClient(app, base_url=LOCAL_ORIGIN) as client:
        enroll_everyone(app)
        yield client


def stage(pilot, **changes):
    reply = pilot.post("/api/director/sources", json={**DRAFT, **changes}, headers=auth("faculty"))
    assert reply.status_code == 201, reply.text
    return reply.json()


def visibility(pilot, doc, status, *, actor="faculty", expected=200):
    reply = pilot.patch(f"/api/director/sources/{doc['id']}", headers=auth(actor),
                        json={"revision": doc["revision"], "status": status})
    assert reply.status_code == expected, reply.text
    return reply.json()


def publish(pilot, **changes):
    return visibility(pilot, stage(pilot, **changes), "active")


def make_flag(pilot, text="How does masking work?", topic="Trial design", actor="learner"):
    reply = pilot.post("/api/flags", headers=auth(actor), json={"text": text, "topic": topic})
    assert reply.status_code == 201
    return "/api/flags/" + reply.json()["id"]


# --- what a resident's assistant sends. No model runs here. -------------------------


def script(words=750):
    """Two hosts taking turns of up to fifty words, all about the first statement."""
    turns = [min(50, words - said) for said in range(0, words, 50)]
    return [{"speaker": "AB"[n % 2], "text": " ".join(["masking"] * size), "rests_on": [1]} for n, size in enumerate(turns)]


def spoken_lines(lines):
    """What a resident and the voice get of these lines. The numbers of the statements stay inside."""
    return [{"speaker": line["speaker"], "text": line["text"]} for line in lines]


NOWHERE = ["qxa", "qxb", "qxc", "qxd", "qxe"]  # No text has these words.


def start(pilot, flag, actor="learner", words=()):
    """Looks for the gap's own words unless a test names others. An assistant has to name at least five."""
    own = next((f for f in pilot.get("/api/flags", headers=auth(actor)).json() if flag.endswith(f["id"])), {})
    words = list(words) or [own[name][:80] for name in ("topic", "text") if own.get(name)]
    return pilot.post(flag + "/bundle/start", headers=auth(actor), json={"words": words + NOWHERE[:max(0, 5 - len(words))]})


def answer(pending, **changes):
    """A valid bundle for whatever was sent: one statement quoted from the first source, one of the assistant's own."""
    return {
        "turn": pending["turn"],
        "explanation": [
            {"text": "A statement taken from the first source.", "basis": "source", "handle": "E1",
             "quote": pending["sources"][0]["text"][:200].rsplit(" ", 1)[0]},
            {"text": "A statement the assistant looked up.", "basis": "new"},
        ],
        "flashcards": [{"front": f"Question {n}", "back": "Answer", "rests_on": [1]} for n in range(3)],
        "podcast_script": script(), **changes,
    }


def submit(pilot, flag, payload, actor="learner"):
    return pilot.post(flag + "/bundle", headers=auth(actor), json=payload)


def check(pilot, flag, actor="learner", **report):
    pending = pilot.post(flag + "/bundle/check/start", headers=auth(actor), json={}).json()
    return pilot.post(flag + "/bundle/check", headers=auth(actor),
                      json={"turn": pending["turn"], "corrections": [], "missing": [], **report})


def read(pilot, flag, actor="learner"):
    return pilot.get(flag + "/bundle", headers=auth(actor)).json()


def ready_bundle(pilot, flag, actor="learner", **changes):
    pending = start(pilot, flag, actor).json()
    assert pending["status"] == "ready_to_build", pending
    assert submit(pilot, flag, answer(pending, **changes), actor).json()["status"] == "needs_check"
    assert check(pilot, flag, actor).json() == {"status": "ready"}
    return pending
