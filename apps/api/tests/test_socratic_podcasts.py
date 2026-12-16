"""The Socratic tutor and the podcast generator (ADR 0025): a session run by the
Mac's own connection and one recorded by a chat host, gaps filed as flags; a
script written from pages and rendered on-device with an injected voice."""

from __future__ import annotations

import time
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import LOCAL_ORIGIN, refusing_factory
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.model.podcasts import check_script, render_lines
from vademecum.model.schemas import PODCAST_SCHEMA, SOCRATIC_SCHEMA
from vademecum.storage import encyclopedia as pages
from vademecum.storage import socratic as sessions
from vademecum.storage.maintenance import EXPORTED_TABLES
from vademecum.storage.sync import DOMI_OWNED, SYNCED_TABLES


class DialogueTurns:
    """A tutor that asks twice, then wraps up with an assessment; a podcast writer beside it."""

    def __init__(self) -> None:
        self.calls = 0
        self.prompts: list[str] = []

    def __call__(self):
        outer = self

        class Runner:
            async def run(self, *, instructions, developer_instructions, prompt, output_schema, max_output_chars=200_000):
                from vademecum.appserver.turns import TurnResult

                outer.prompts.append(prompt)
                if output_schema is PODCAST_SCHEMA:
                    return TurnResult(
                        payload={
                            "title": "Lactate, two ways",
                            "lines": [{"speaker": "A", "text": "Welcome. Today, lactate in sepsis."}, {"speaker": "B", "text": "Why does it matter?"}, {"speaker": "A", "text": "Above 2 mmol/L marks hypoperfusion."}],
                            "takeaways": ["Lactate above 2 mmol/L marks hypoperfusion."],
                        },
                        raw_chars=10, turn_id="t", duration_ms=1.0,
                    )
                assert output_schema is SOCRATIC_SCHEMA
                outer.calls += 1
                empty = {"differential": "", "treatment": "", "knowledge_strengths": "", "knowledge_gaps": [], "summary": ""}
                if outer.calls == 1:
                    payload = {"acknowledgement": "", "question": "A 60-year-old presents with fever and hypotension. What is on your differential?", "probe": "differential", "done": False, "assessment": empty}
                elif outer.calls == 2:
                    payload = {"acknowledgement": "Sepsis is a sound first thought.", "question": "What would you give first, and why?", "probe": "treatment", "done": False, "assessment": empty}
                else:
                    payload = {
                        "acknowledgement": "Good: fluids first.", "question": "That is where we will stop today.", "probe": "wrap_up", "done": True,
                        "assessment": {"differential": "Reasoned from sepsis outward.", "treatment": "Fluids first, pressors named.", "knowledge_strengths": "Knew the lactate threshold.", "knowledge_gaps": ["Vasopressor thresholds", "Lactate clearance targets"], "summary": "Sound on the basics; thresholds to revisit."},
                    }
                return TurnResult(payload=payload, raw_chars=10, turn_id="t", duration_ms=1.0)

        return Runner()


def _page(connection, topic="sepsis lactate"):
    return pages.upsert_entry(connection, topic=topic, title="Lactate in sepsis", specialty_id=None, summary="Lactate above 2 mmol/L marks hypoperfusion.", sections=[], point_ids=[], points_hash_value="h")






def test_a_script_is_checked_and_rendered_line_by_line() -> None:
    checked = check_script({"title": " Lactate,  two ways ", "lines": [{"speaker": "A", "text": " Welcome. [p1] "}, {"speaker": "C", "text": "Hm [p2, r1]"}, {"speaker": "B", "text": "[p3]"}], "takeaways": ["One. [p1]", 2]})
    assert checked["title"] == "Lactate, two ways" and [l["text"] for l in checked["lines"]] == ["Welcome.", "Hm"] and checked["takeaways"] == ["One."]

    spoken: list[tuple[str, str]] = []

    def synth(text: str, voice: str, target: Path) -> None:
        spoken.append((voice, text))
        with wave.open(str(target), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(24000)
            out.writeframes(b"\x01\x00" * 24000)

    def encode(source: Path, target: Path) -> None:
        target.write_bytes(source.read_bytes())

    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "out" / "episode.m4a"
        size, seconds = render_lines([{"speaker": "A", "text": "Hello."}, {"speaker": "B", "text": "Hi."}], {"A": "Samantha", "B": "Daniel"}, target, synth=synth, encode=encode)
    assert spoken == [("Samantha", "Hello."), ("Daniel", "Hi.")]
    assert seconds == 3 and size > 4 * 24000, "two seconds of speech and two pauses, encoded"


def test_an_episode_is_written_from_pages_and_rendered_on_the_mac(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data", host="127.0.0.1", port=8765, sources_folder_enabled=False)
    app = create_app(settings, transport_factory=refusing_factory())
    with TestClient(app, base_url=LOCAL_ORIGIN) as c:
        from vademecum.db import connect

        turns = DialogueTurns()
        for workspace in app.state.workspaces._open.values():  # noqa: SLF001
            workspace.turn_factory = turns
        connection = connect(app.state.database_path)
        try:
            page = _page(connection)
        finally:
            connection.close()
        listed = c.get("/api/podcasts").json()
        assert listed["episodes"] == [] and listed["can_write"] is True and "spoken on-device" in listed["disclosure"]
        assert c.post("/api/podcasts", json={"pick": "chosen", "entry_ids": []}).status_code == 409

        created = c.post("/api/podcasts", json={"pick": "today"})
        assert created.status_code == 202, created.text
        episode_id = created.json()["id"]
        for _ in range(100):
            episode = c.get(f"/api/podcasts/{episode_id}").json()
            if episode["status"] == "scripted":
                break
            time.sleep(0.05)
        assert episode["status"] == "scripted" and episode["title"] == "Lactate, two ways" and episode["words"] > 5
        assert episode["entry_ids"] == [page.id] and "THE HOSTS' SOURCE NOTES (1)" in turns.prompts[-1]
        assert c.get(f"/api/podcasts/{episode_id}/audio").status_code == 409, "not rendered yet"

        def synth(text: str, voice: str, target: Path) -> None:
            with wave.open(str(target), "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(24000)
                out.writeframes(b"\x01\x00" * 2205)

        app.state.podcast_synth = synth
        app.state.podcast_encode = lambda source, target: target.write_bytes(source.read_bytes())
        rendered = c.post(f"/api/podcasts/{episode_id}/render", json={"voice_a": "Nobody", "voice_b": ""}).json()
        assert rendered["status"] == "rendered" and rendered["has_audio"] and rendered["duration_seconds"] >= 1
        assert rendered["voices"] == {"A": "Samantha", "B": "Daniel"}, "an unknown voice falls back to the default"
        audio = c.get(f"/api/podcasts/{episode_id}/audio")
        assert audio.status_code == 200 and audio.headers["content-type"].startswith("audio/mp4") and len(audio.content) > 1000
        # Finished: to the archive, and back again if the owner says so.
        archived = c.post(f"/api/podcasts/{episode_id}/listened", json={"listened": True}).json()
        assert archived["archived"] is True and archived["listened_at"]
        assert c.get("/api/podcasts").json()["episodes"][0]["archived"] is True
        assert c.post(f"/api/podcasts/{episode_id}/listened", json={"listened": False}).json()["archived"] is False
        c.post(f"/api/podcasts/{episode_id}/listened", json={})
        assert c.delete(f"/api/podcasts/{episode_id}").status_code == 204
        assert c.get("/api/podcasts").json()["episodes"] == []

        # Asked for in the owner's words: written and voiced at once (ADR 0027).
        assert c.post("/api/podcasts", json={"pick": "request", "request": "  "}).status_code == 409
        asked = c.post("/api/podcasts", json={"pick": "request", "request": "Lactate targets in septic shock"})
        assert asked.status_code == 202, asked.text
        asked_id = asked.json()["id"]
        assert "voiced as soon as" in asked.json()["note"]
        for _ in range(200):
            episode = c.get(f"/api/podcasts/{asked_id}").json()
            if episode["status"] in ("rendered", "failed"):
                break
            time.sleep(0.05)
        assert episode["status"] == "rendered" and episode["has_audio"], episode.get("status_detail")
        assert episode["request"] == "Lactate targets in septic shock" and episode["progress"] is None
        assert "THE OWNER ASKED FOR AN EPISODE ON" in turns.prompts[-1]

        # Ten waiting is the most: an eleventh is refused until one is heard or removed.
        from vademecum.storage import podcasts as store

        connection = connect(app.state.database_path)
        try:
            for index in range(9):
                store.create_episode(connection, title=f"Waiting {index}", entry_ids=[])
        finally:
            connection.close()
        listed = c.get("/api/podcasts").json()
        assert listed["waiting"] == 10 and listed["max_hosted"] == 10
        full = c.post("/api/podcasts", json={"pick": "request", "request": "Sepsis"})
        assert full.status_code == 409 and "10 episodes waiting" in full.text
        c.post(f"/api/podcasts/{asked_id}/listened", json={"listened": True})
        assert c.get("/api/podcasts").json()["waiting"] == 9


def test_the_new_tables_sync_and_export() -> None:
    assert "socratic_sessions" in SYNCED_TABLES and "socratic_sessions" not in DOMI_OWNED and "socratic_sessions" in EXPORTED_TABLES
    assert "podcast_episodes" in SYNCED_TABLES and "podcast_episodes" in DOMI_OWNED and "podcast_episodes" in EXPORTED_TABLES
    assert "podcast_listens" in SYNCED_TABLES and "podcast_listens" not in DOMI_OWNED, "finished on the phone, archived on the Mac"
    assert sessions.MAX_EXCHANGES == 12





def test_a_copy_without_the_audio_file_offers_no_player(tmp_path) -> None:
    """The audio stays on the Mac that rendered it; the cloud copy has the record
    but not the file, so it must not offer a player that cannot load."""
    from fastapi.testclient import TestClient

    from conftest import LOCAL_ORIGIN, refusing_factory
    from vademecum.app import create_app
    from vademecum.config import Settings
    from vademecum.db import connect
    from vademecum.storage import podcasts as store

    settings = Settings(data_dir=tmp_path / "data", host="127.0.0.1", port=8765, sources_folder_enabled=False)
    app = create_app(settings, transport_factory=refusing_factory())
    with TestClient(app, base_url=LOCAL_ORIGIN) as c:
        connection = connect(app.state.database_path)
        try:
            episode = store.create_episode(connection, title="Rendered elsewhere", entry_ids=[])
            store.set_rendered(connection, episode.id, audio_name="elsewhere.m4a", audio_bytes=1000, duration_seconds=60, voices={})
        finally:
            connection.close()
        listed = c.get("/api/podcasts").json()["episodes"][0]
        assert listed["has_audio"] is False and listed["audio_elsewhere"] is True
        assert c.get(f"/api/podcasts/{episode.id}").json()["audio_elsewhere"] is True


def test_text_is_made_speakable_and_kokoro_waits_for_its_files(tmp_path) -> None:
    """ADR 0027: the voice reads words, not symbols; Kokoro is offered only once
    its package and files are on the Mac, and the Mac's own voices stay otherwise."""
    from vademecum.model import kokoro
    from vademecum.model import podcasts as service
    from vademecum.model.speakable import speakable

    assert speakable("S. aureus: 2-4 mg/kg q8h vs. oral") == "Staphylococcus aureus: 2 to 4 milligrams per kilogram every 8 hours versus oral"
    assert speakable("IgE ≥ 500 IU/mL (~70%) [3].") == "IgE greater than or equal to 500 international units per milliliter (about 70 percent)."
    assert speakable("BP 90/60 mmHg on TMP/SMX") == "BP 90 over 60 millimeters of mercury on TMP SMX"
    assert not kokoro.ready(tmp_path) and kokoro.listed(tmp_path) == []
    assert service.default_voices(tmp_path) == service.DEFAULT_VOICES
    spoken: list[tuple[str, str]] = []
    original = service.say_synth
    service.say_synth = lambda text, voice, target: spoken.append((text, voice))  # type: ignore[assignment]
    try:
        service.synth_for(tmp_path)("Hello.", "kokoro:af_heart", tmp_path / "x.wav")
    finally:
        service.say_synth = original  # type: ignore[assignment]
    assert spoken == [("Hello.", service.DEFAULT_VOICES["A"])], "a Kokoro voice without Kokoro falls back to the Mac's"


def test_rendering_runs_in_a_process_of_its_own(tmp_path) -> None:
    """ADR 0027: synthesis in the server's process stalled every request; it runs apart."""
    import asyncio
    import shutil

    import pytest

    from vademecum.model import podcasts as service

    if shutil.which("say") is None or shutil.which("afconvert") is None:
        pytest.skip("needs the Mac's say and afconvert")
    target = tmp_path / "episode.m4a"
    size, seconds = asyncio.run(
        service._render_elsewhere([{"speaker": "A", "text": "Two to four milligrams."}], {"A": "Samantha", "B": "Daniel"}, target, None)
    )
    assert target.is_file() and size == target.stat().st_size and size > 0 and seconds >= 1



def test_progress_runs_from_writing_through_voicing(tmp_path) -> None:
    from vademecum.storage import podcasts as store

    assert store.progress(tmp_path, "pod_x") is None
    store.set_progress(tmp_path, "pod_x", "writing")
    writing = store.progress(tmp_path, "pod_x")
    assert writing["stage"] == "writing" and 0 <= writing["percent"] < store.WRITING_SHARE
    store.set_progress(tmp_path, "pod_x", "rendering", 5, 10)
    assert store.progress(tmp_path, "pod_x") == {"stage": "rendering", "percent": 65, "label": "Voicing line 6 of 10"}
    store.set_progress(tmp_path, "pod_x", "rendering", 10, 10)
    assert store.progress(tmp_path, "pod_x")["percent"] == 100
    store.clear_progress(tmp_path, "pod_x")
    assert store.progress(tmp_path, "pod_x") is None


def test_written_unheard_episodes_without_audio_are_the_ones_to_voice(connection) -> None:
    """Feedback of 9 October: every written episode gets audio on the Mac, so the phone
    plays a recording rather than the browser's own voice."""
    from vademecum.storage import podcasts as store

    draft = store.create_episode(connection, title="Draft", entry_ids=[])
    written = store.create_episode(connection, title="Written", entry_ids=[])
    store.set_script(connection, written.id, title="Written", script=[{"speaker": "A", "text": "Hello."}], takeaways=[])
    assert [e.id for e in store.unheard_without_audio(connection)] == [written.id]
    assert draft.id not in {e.id for e in store.unheard_without_audio(connection)}
