"""The owner's feedback of 13 October (ADR 0038): podcasts are lectures on a topic, with
pronunciations the script supplies; the tutor and the podcast take up gaps first; Socratic
topics are ready in advance, a case or a guideline review; a session is graded when it
ends, and a gap seen again is said to be still open."""

from __future__ import annotations

import time
from pathlib import Path

from conftest import LOCAL_ORIGIN, refusing_factory
from fastapi.testclient import TestClient

from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.db import connect
from vademecum.model import lexicon, prompts
from vademecum.model.podcasts import about_the_notes, check_script, reviews_its_notes
from vademecum.model.schemas import (
    PODCAST_SCHEMA,
    SOCRATIC_OPENINGS_SCHEMA,
    SOCRATIC_REVIEW_SCHEMA,
    SOCRATIC_SCHEMA,
)
from vademecum.storage import encyclopedia as pages
from vademecum.storage import flags as flag_store
from vademecum.storage import learner
from vademecum.storage.sync import DOMI_OWNED, SYNCED_TABLES

EMPTY = {"differential": "", "treatment": "", "knowledge_strengths": "", "knowledge_gaps": [], "summary": "", "rubric": []}
GRADED = {
    "differential": "Started from sepsis.",
    "treatment": "",
    "knowledge_strengths": "Knew the threshold.",
    "knowledge_gaps": ["Vasopressor thresholds", "Lactate clearance targets"],
    "summary": "Sound start.",
    "rubric": [{"domain": "differential", "score": 3, "evidence": "sepsis first", "full_credit": "Name cardiogenic shock.", "reason": "One cause missed."}],
}
REVIEW_OF_THE_PAGE = [
    {"speaker": "A", "text": "Today we cover the page on lactate."},
    {"speaker": "B", "text": "What does the page say about clearance?"},
    {"speaker": "A", "text": "The page does not specify a target."},
    {"speaker": "B", "text": "Lactate above two marks hypoperfusion."},
]
LECTURE = [
    {"speaker": "A", "text": "Lactate in sepsis matters on every night shift."},
    {"speaker": "B", "text": "Why does it rise?"},
    {"speaker": "A", "text": "Mostly adrenergic drive, not only hypoperfusion; start dapagliflozin later."},
]


class Model:
    """Stands in for the Mac's own connection: answers each kind of turn, and records what it was asked."""

    def __init__(self, *, first_script=LECTURE) -> None:
        self.prompts: list[tuple[str, str]] = []
        self.first_script = first_script

    def __call__(self):
        outer = self

        class Runner:
            async def run(self, *, instructions, developer_instructions, prompt, output_schema, max_output_chars=200_000):
                from vademecum.appserver.turns import TurnResult

                if output_schema is PODCAST_SCHEMA:
                    outer.prompts.append(("podcast", prompt))
                    again = prompt.startswith(prompts.PODCAST_AGAIN)
                    payload = {
                        "title": "Lactate in sepsis",
                        "lines": LECTURE if again else outer.first_script,
                        "takeaways": ["Lactate above two marks hypoperfusion."],
                        "pronunciations": [{"word": "tocilizumab", "sounds_like": "toe sih LIZ oo mab"}, {"word": "Sjögren", "sounds_like": "SHOW grin"}],
                    }
                elif output_schema is SOCRATIC_OPENINGS_SCHEMA:
                    outer.prompts.append(("openings", prompt))
                    payload = {
                        "openings": [
                            {"handle": "T1", "kind": "case", "title": "Sepsis: hypotension after a UTI", "opening": "A 70-year-old with a UTI is hypotensive. What is on your differential?"},
                            {"handle": "T1", "kind": "guideline", "title": "Sepsis: Surviving Sepsis 2021", "opening": "We follow Surviving Sepsis 2021. What does it recommend first?"},
                            {"handle": "T1", "kind": "case", "title": "A duplicate", "opening": "Dropped: one case per topic."},
                            {"handle": "T9", "kind": "case", "title": "Not a handle given", "opening": "Dropped."},
                        ]
                    }
                elif output_schema is SOCRATIC_REVIEW_SCHEMA:
                    outer.prompts.append(("review", prompt))
                    payload = {"title": "Something else", "topic": "Something else", "assessment": GRADED}
                else:
                    assert output_schema is SOCRATIC_SCHEMA
                    outer.prompts.append(("turn", prompt))
                    if prompt.startswith(prompts.SOCRATIC_FINISH) or prompts.SOCRATIC_FINISH in prompt:
                        payload = {"acknowledgement": "", "question": "We stop here.", "probe": "wrap_up", "done": True, "assessment": GRADED}
                    else:
                        payload = {"acknowledgement": "", "question": "What is on your differential?", "probe": "differential", "done": False, "assessment": EMPTY}
                return TurnResult(payload=payload, raw_chars=10, turn_id="t", duration_ms=1.0)

        return Runner()


def _app(tmp_path: Path, **extra):
    settings = Settings(data_dir=tmp_path / "data", host="127.0.0.1", port=8765, sources_folder_enabled=False, **extra)
    return create_app(settings, transport_factory=refusing_factory())


def _use(app, model: Model) -> None:
    for workspace in app.state.workspaces._open.values():
        workspace.turn_factory = model


def _page(connection, topic="Lactate in sepsis", title="Lactate in sepsis"):
    return pages.upsert_entry(
        connection, topic=topic, title=title, specialty_id=None, summary="Lactate above 2 mmol/L marks hypoperfusion.",
        sections=[], point_ids=[], points_hash_value="h",
    )


def _written(episode: dict):
    return episode if episode["status"] in ("scripted", "rendered", "failed") else None


def _assessed(session: dict):
    return session if session["assessed"] else None


def _wait(predicate, seconds: float = 5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    return predicate()


# --- podcasts --------------------------------------------------------------------------


def test_a_line_about_the_notes_is_dropped_and_a_review_of_them_is_written_again() -> None:
    assert about_the_notes("The page does not specify a target.") and about_the_notes("This encyclopedia entry is short.")
    assert not about_the_notes("The lecture notes from the White Book put it simply.") and not about_the_notes("Page the fellow overnight.")
    assert not about_the_notes("The notes showed a rising lactate."), "said on the wards: never dropped alone"
    assert reviews_its_notes({"lines": [{"speaker": "A", "text": "Our notes say little here."}, {"speaker": "B", "text": "Lactate rises."}]})
    checked = check_script({"title": "t", "lines": REVIEW_OF_THE_PAGE, "takeaways": [], "pronunciations": []})
    assert [line["text"] for line in checked["lines"]] == ["Lactate above two marks hypoperfusion."]
    assert reviews_its_notes({"lines": REVIEW_OF_THE_PAGE}) and not reviews_its_notes({"lines": LECTURE})
    assert "never the notes" in prompts.PODCAST_DEVELOPER and "'pronunciations'" in prompts.PODCAST_DEVELOPER
    assert "THE TOPIC OF THE LECTURE" in prompts.podcast_prompt(["x"], topic="Lactate")


def test_an_episode_that_reviews_its_page_is_rewritten_as_a_lecture_and_its_words_are_learned(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app, base_url=LOCAL_ORIGIN) as c:
        model = Model(first_script=REVIEW_OF_THE_PAGE)
        _use(app, model)
        connection = connect(app.state.database_path)
        try:
            page = _page(connection)
        finally:
            connection.close()
        created = c.post("/api/podcasts", json={"pick": "chosen", "entry_ids": [page.id]}).json()
        episode = _wait(lambda: _written(c.get(f"/api/podcasts/{created['id']}").json()))
        assert [kind for kind, _ in model.prompts] == ["podcast", "podcast"], "written once more, told why"
        assert model.prompts[1][1].startswith(prompts.PODCAST_AGAIN)
        assert [line["text"] for line in episode["script"]] == [line["text"] for line in LECTURE]
        voices = app.state.database_path.parent / "voices"
        learned = lexicon.learned_entries(voices)
        assert learned == {"tocilizumab": "toe sih LIZ oo mab"}, "a word the built-in list says (Sjögren) is left to it"


def test_learned_words_give_way_to_the_owners_and_are_said_syllable_by_syllable(tmp_path: Path) -> None:
    class Tokenizer:
        def phonemize(self, text: str, lang: str = "en-us") -> str:
            return f"[{text.strip()}]"

        def known(self, sounds: str) -> str:
            return sounds

    lexicon.save_owner_entries(tmp_path, {"tocilizumab": "/toʊsɪˈlɪzuːmæb/"})
    assert lexicon.learn(tmp_path, [{"word": "tocilizumab", "sounds_like": "x"}, {"word": "eculizumab", "sounds_like": "ek you LIZ oo mab"}]) == 1
    said = lexicon.spliced(Tokenizer(), "Give tocilizumab or eculizumab.", "en-us", lexicon.owner_entries(tmp_path), lexicon.learned_entries(tmp_path))
    assert "toʊsɪˈlɪzuːmæb" in said and "[ek][you][lˈiz][oo][mab]" in said


# --- gaps first --------------------------------------------------------------------------


def test_gaps_come_first_and_a_gap_seen_again_comes_to_the_front(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app, base_url=LOCAL_ORIGIN):
        connection = connect(app.state.database_path)
        try:
            lactate = _page(connection)
            pe = _page(connection, topic="Pulmonary embolism", title="Pulmonary embolism")
            _page(connection, topic="Asthma", title="Asthma")
            first = flag_store.create_flag(connection, text="Unsure of PE risk scores", topic="Pulmonary embolism")
            time.sleep(0.01)
            flag_store.create_flag(connection, text="Lactate clearance", topic="Lactate in sepsis")
            ranked = learner.priorities(connection, limit=3)
            assert [item["entry_id"] for item in ranked[:2]] == [lactate.id, pe.id] and ranked[0]["flag_id"]
            assert ranked[2]["flag_id"] is None, "then pages by need"
            time.sleep(0.01)
            flag_store.update_flag(connection, first.id)  # seen again in a session
            assert learner.priorities(connection, limit=1)[0]["entry_id"] == pe.id
        finally:
            connection.close()


def test_an_episode_from_my_improvement_areas_is_one_topic_a_gap_first(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app, base_url=LOCAL_ORIGIN) as c:
        _use(app, Model())
        connection = connect(app.state.database_path)
        try:
            _page(connection)
            pe = _page(connection, topic="Pulmonary embolism", title="Pulmonary embolism")
            flag_store.create_flag(connection, text="Unsure of PE risk scores", topic="Pulmonary embolism")
            time.sleep(0.01)
            flag_store.create_flag(connection, text="VEXAS syndrome", topic="VEXAS syndrome")
        finally:
            connection.close()
        first = c.post("/api/podcasts", json={"pick": "improvement"}).json()
        assert first["request"] == "VEXAS syndrome" and first["entry_ids"] == [], "the newest gap, with no page, is an episode asked for on it"
        second = c.post("/api/podcasts", json={"pick": "improvement"}).json()
        assert second["entry_ids"] == [pe.id], "then the next gap, not the one just taken"


# --- graded at the end -------------------------------------------------------------------








# --- topics ready in advance ---------------------------------------------------------------




def _openings_written(model: Model) -> int:
    return sum(1 for kind, _ in model.prompts if kind == "openings")






def test_topics_are_the_macs_and_sync_to_the_phone() -> None:
    assert "socratic_openings" in SYNCED_TABLES and "socratic_openings" in DOMI_OWNED




# --- an episode asked for on the phone (feedback of 15 October) ---------------------------


def test_the_phones_copy_takes_an_episode_request_for_source_to_write(tmp_path: Path) -> None:
    app = _app(tmp_path, model_provider="host", sync_role="foris")
    with TestClient(app, base_url=LOCAL_ORIGIN) as c:
        listed = c.get("/api/podcasts").json()
        assert listed["can_write"] is True and listed["writes_on_source"] is True
        asked = c.post("/api/podcasts", json={"pick": "request", "request": "Hyponatraemia workup"})
        assert asked.status_code == 202, asked.text
        episode = asked.json()
        assert episode["status"] == "draft" and episode["request"] == "Hyponatraemia workup" and "next time it syncs" in episode["note"]
    # A copy with no model and no Mac behind it still says so.
    plain = _app(tmp_path / "other", model_provider="host")
    with TestClient(plain, base_url=LOCAL_ORIGIN) as c:
        assert c.get("/api/podcasts").json()["can_write"] is False
        assert c.post("/api/podcasts", json={"pick": "request", "request": "x"}).status_code == 409


def test_source_writes_a_draft_that_arrived_from_the_phone(tmp_path: Path) -> None:
    import asyncio

    from vademecum import app as app_module
    from vademecum.storage import podcasts as episodes

    app = _app(tmp_path)
    with TestClient(app, base_url=LOCAL_ORIGIN):
        connection = connect(app.state.database_path)
        try:
            _page(connection)
            draft = episodes.create_episode(connection, title="Lactate", entry_ids=[], request="Lactate in sepsis", auto_render=True)
            connection.execute("UPDATE podcast_episodes SET created_at = '2026-01-01T00:00:00.000Z' WHERE id = ?", (draft.id,))
            connection.commit()
            fresh = episodes.create_episode(connection, title="Just asked here", entry_ids=[], request="x")
            directory = tmp_path / "podcasts"
            assert [e.id for e in episodes.drafts_to_write(connection, directory)] == [draft.id], "one just made here is left to its own writer"
            episodes.set_progress(directory, draft.id, "writing")
            assert episodes.drafts_to_write(connection, directory) == [], "nor one being written now"
            episodes.clear_progress(directory, draft.id)
        finally:
            connection.close()
        assert fresh.status == "draft"

        workspace = next(iter(app.state.workspaces._open.values()))  # noqa: SLF001
        workspace.turn_factory = Model()
        real_sleep = asyncio.sleep

        async def quick(_seconds: float) -> None:
            await real_sleep(0)

        async def run_once() -> str:
            app_module.asyncio.sleep = quick
            task = asyncio.create_task(app_module._voice_waiting(app, workspace.database_path, workspace.source_dir, workspace=workspace))
            try:
                for _ in range(2000):
                    connection = connect(workspace.database_path)
                    try:
                        status = episodes.get_episode(connection, draft.id).status
                    finally:
                        connection.close()
                    if status != "draft":
                        return status
                    await real_sleep(0.005)
                return status
            finally:
                task.cancel()
                app_module.asyncio.sleep = real_sleep

        assert asyncio.run(run_once()) == "scripted"
