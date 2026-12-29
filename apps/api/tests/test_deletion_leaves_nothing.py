"""A deleted question is gone from every table, from the file itself and from every copy made afterwards."""

import importlib.util
import sqlite3
import tarfile
from contextlib import closing

import httpx
import pytest
from conftest import LOCAL_ORIGIN
from hosted import (
    answer,
    auth,
    check,
    make_flag,
    publish,
    read,
    script,
    start,
    submit,
)
from hosted import (
    pilot as pilot_fixture,  # noqa: F401 - registers the shared pilot fixture
)
from vademecum.config import Settings, find_repo_root
from vademecum.db import connect
from vademecum.storage import flags
from vademecum.tenancy import SharedStoreResolver, prepare_workspace_database

# One made-up word for each place a question and its bundle keep words in.
WORDS = ("zorvexa", "quillmark", "brantwick", "allocation concealment", "ploverdene", "marshwort", "tindercress", "vellumgate", "osierbeck")


def tables(database):
    with closing(sqlite3.connect(database)) as db:
        names = [name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {name: " ".join(str(value) for row in db.execute(f'SELECT * FROM "{name}"') for value in row).lower() for name in names}


def everything(folder):
    """Every table, every byte and every file name under a folder: the database, what SQLite keeps beside it, recordings."""
    files = [path for path in folder.rglob("*") if path.is_file()]
    return (
        " ".join(text for path in files if path.suffix == ".sqlite3" for text in tables(path).values())
        + " ".join(path.name for path in files) + b" ".join(path.read_bytes() for path in files).decode("latin-1").lower())


def build(pilot, flag):
    pending = start(pilot, flag, words=["masking", "concealment"]).json()
    bundle = answer(
        pending,
        explanation=[
            {"text": "Brantwick statement from the source.", "basis": "source", "handle": "E1", "quote": "Compare allocation concealment with masking."},
            {"text": "Another of the assistant's own.", "basis": "new"},
        ],
        flashcards=[{"front": "Ploverdene?", "back": "Marshwort.", "rests_on": [1]}] * 3,
        podcast_script=[{"speaker": "B", "text": "Tindercress?"}, *script()],
        pronunciations=[{"word": "vellumgate", "sounds_like": "VEL um gate"}],
        outdated=[{"handle": "E1", "note": "Osierbeck holds now."}],
    )
    assert submit(pilot, flag, bundle).json()["status"] == "needs_check"
    assert check(pilot, flag).json() == {"status": "ready"}


@pytest.fixture
def copies(tmp_path, monkeypatch):
    """The hosted machine's own backup script, pointed at this test's records. Returns what a new copy of a resident holds."""
    spec = importlib.util.spec_from_file_location("hosted_backup", find_repo_root() / "deploy/vm/backup.py")
    backup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backup)
    monkeypatch.setattr(backup, "DATA", tmp_path / "pilot")
    monkeypatch.setattr(backup, "COPIES", tmp_path / "copies")
    backup.COPIES.mkdir()
    (backup.DATA / "mcp").mkdir()
    with closing(sqlite3.connect(backup.DATA / "mcp/access.sqlite3")) as sign_ins:
        sign_ins.execute("CREATE TABLE learners (id TEXT)")       # Stands in for the gateway's. Without it no copy is made.

    def copy(name):
        with tarfile.open(backup.make()) as pack:
            pack.extractall(tmp_path / name, filter="data")
        return everything(tmp_path / name / "learners" / "private_learner")

    return copy


def test_a_deleted_question_leaves_no_trace_in_the_records_or_in_a_later_copy(pilot, tmp_path, copies):
    publish(pilot)
    own = tmp_path / "pilot" / "learners" / "private_learner"
    gone, stays = make_flag(pilot, "How does zorvexa masking work?", "Quillmark trials"), make_flag(pilot, "What is fernhollow?", "Sedgemoor")
    for flag in (gone, stays):
        build(pilot, flag)
    # Cleared once and opened again, so there is a receipt as well.
    assert pilot.post(gone + "/clear", headers=auth("learner"), json={}).json()["id"]
    assert pilot.patch(gone, headers=auth("learner"), json={"status": "open"}).status_code == 200
    assert read(pilot, gone)["status"] == read(pilot, stays)["status"] == "ready"

    def known(flag):
        """The question's id and the ids of everything that hangs on it."""
        flag_id = flag.rpartition("/")[2]
        with closing(sqlite3.connect(own / "vademecum.sqlite3")) as db:
            return [flag_id, *(found for table in ("gap_bundles", "gap_bundle_turns", "learning_events")
                               for (found,) in db.execute(f"SELECT id FROM {table} WHERE flag_id = ?", (flag_id,)))]

    traces, kept = [*known(gone), "zorvexa", "quillmark"], [*known(stays), "fernhollow", "sedgemoor"]
    assert {one.partition("_")[0] for one in traces} >= {"kgf", "bundle", "turn", "evt"}
    (own / "podcasts").mkdir(exist_ok=True)
    for bundle in (one for one in traces + kept if one.startswith("bundle_")):
        (own / "podcasts" / f"{bundle}.mp3").write_bytes(b"recording")
    for found in (everything(own), copies("before")):
        assert not [one for one in (*WORDS, *traces, *kept) if one not in found]

    assert pilot.delete(gone, headers=auth("learner")).status_code == 204
    for place, found in (("the records", everything(own)), ("a later copy", copies("after")), ("the whole server", everything(tmp_path / "pilot"))):
        assert not [one for one in traces if one in found], place
        assert not [one for one in kept if one not in found], place
    # The other question's bundle has the same words. When it goes, they go as well.
    assert pilot.delete(stays, headers=auth("learner")).status_code == 204
    for place, found in (("the records", everything(own)), ("a later copy", copies("last"))):
        assert not [one for one in (*WORDS, *traces, *kept) if one in found], place
    assert not list((own / "podcasts").iterdir())


def test_of_everything_deleted_only_the_note_to_the_director_stays(pilot, tmp_path):
    """The page about records says so. The note is about a library text and names nobody."""
    publish(pilot)
    question = make_flag(pilot, "How does zorvexa masking work?", "Quillmark trials")
    build(pilot, question)
    reply = pilot.request("DELETE", "/api/workspace", headers=auth("learner"), json={"confirm": "delete everything"})
    assert reply.status_code == 200
    note, = pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]
    assert note["body"] == "Osierbeck holds now."
    left = everything(tmp_path / "pilot")
    # The library keeps its own text, which the bundle had quoted.
    assert {one for one in (*WORDS, question.rpartition("/")[2]) if one in left} == {"osierbeck", "allocation concealment"}


def test_a_request_that_was_let_in_before_everything_was_deleted_brings_nothing_back(pilot, tmp_path, monkeypatch):
    """An assistant is still writing while the resident leaves. Its request passed the check, then waited its turn."""
    make_flag(pilot, "How does zorvexa masking work?")
    workspaces = pilot.app.state.workspaces
    opens = workspaces.get

    async def overtaken(*asked):
        monkeypatch.setattr(workspaces, "get", opens)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(pilot.app), base_url=LOCAL_ORIGIN) as desk:
            gone = await desk.request("DELETE", "/api/workspace", headers=auth("learner"), json={"confirm": "delete everything"})
        assert gone.status_code == 200
        return await opens(*asked)

    monkeypatch.setattr(workspaces, "get", overtaken)
    late = pilot.post("/api/flags", headers=auth("learner"), json={"text": "What is fernhollow?"})
    assert late.status_code == 401
    assert not (tmp_path / "pilot" / "learners" / "private_learner").exists()


def change_log(database):
    with closing(sqlite3.connect(database)) as db:
        triggers = db.execute("SELECT count(*) FROM sqlite_master WHERE type = 'trigger' AND sql LIKE '%sync_log%'").fetchone()[0]
        return triggers, db.execute("SELECT count(*) FROM sync_log").fetchone()[0]


def test_the_retired_change_log_is_dropped_in_the_hosted_profile_and_stays_in_a_personal_copy(tmp_path):
    records = tmp_path / "vademecum.sqlite3"
    personal = Settings(data_dir=tmp_path)
    hosted = Settings(data_dir=tmp_path, tenancy="multi", model_provider="host", pilot_enabled=True)

    def ask_and_delete():
        with closing(connect(records)) as db:
            flag = flags.create_flag(db, text="How does masking work?").id
            flags.delete_flag(db, flag)
        return flag

    prepare_workspace_database(records, personal)
    flag, before = ask_and_delete(), change_log(records)
    assert before[0] > 100 and flag in tables(records)["sync_log"]
    prepare_workspace_database(records, personal)
    assert change_log(records) == before

    prepare_workspace_database(records, hosted)
    again = ask_and_delete()
    assert change_log(records) == (0, 0) and not [one for one in (flag, again) if one in everything(tmp_path)]
    # A later release may bring such a trigger again. It goes at the next start.
    with closing(connect(records)) as db:
        db.execute("CREATE TRIGGER sync_later AFTER INSERT ON knowledge_gap_flags BEGIN"
                   " INSERT INTO sync_log (table_name, row_key, op, at) VALUES ('knowledge_gap_flags', NEW.id, 'upsert', 'now'); END")
    ask_and_delete()
    assert change_log(records) == (1, 1)
    prepare_workspace_database(records, hosted)
    assert change_log(records) == (0, 0)


def test_every_connection_overwrites_what_it_deletes_whatever_the_system_does(tmp_path):
    path = tmp_path / "access.sqlite3"
    resolver = SharedStoreResolver(path)
    with pytest.raises(sqlite3.OperationalError):
        resolver._open()
    assert not path.exists()  # Only the gateway initializes sign-in storage.
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE app_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    for opened in (connect(tmp_path / "records.sqlite3"), resolver._open()):
        with closing(opened) as db:
            assert db.execute("PRAGMA secure_delete").fetchone()[0] == 1
