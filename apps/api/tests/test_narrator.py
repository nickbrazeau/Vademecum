"""ADR 0046: a bundle's podcast is read aloud on this server, for its own resident and no one else.

A stand-in reader writes the script it was given to the target file, so a test can see
exactly what reached the voice. No speech model runs here.
"""

import json
import logging
import sys
import time
from types import SimpleNamespace

import pytest
from conftest import LOCAL_ORIGIN
from fastapi.testclient import TestClient
from hosted import (
    answer,
    auth,
    check,
    enroll_everyone,
    spoken_lines,
    hosted_app,
    make_flag,
    publish,
    read,
    ready_bundle,
    script,
    start,
    submit,
    visibility,
)
from vademecum.model import narrate, narrator, speech
from vademecum.model.narrator import Narrator

READER = """
import sys, time
from pathlib import Path
here, target = Path(sys.argv[1]), Path(sys.argv[2])
heard = sys.stdin.read()
with (here / "started").open("a") as log:
    log.write(target.stem + "\\n")
while (here / "wait").exists():
    time.sleep(0.02)
if (here / "fail").exists():
    print("ValueError")
    print(heard, file=sys.stderr)
    sys.exit(1)
target.write_text(heard)
"""


class Desk:
    """A resident's browser, with a reader that can be paused or made to fail."""

    def __init__(self, client, folder):
        self.client, self.folder = client, folder

    def pause(self):
        (self.folder / "wait").touch()

    def go_on(self):
        (self.folder / "wait").unlink()

    def started(self):
        log = self.folder / "started"
        return log.read_text().split() if log.exists() else []

    def audio(self, flag, actor="learner"):
        return read(self.client, flag, actor)["podcast"]["audio"]

    def listen(self, flag, actor="learner"):
        return self.client.get(flag + "/bundle/podcast", headers=auth(actor))

    def recordings(self):
        return sorted(self.client.app.state.settings.data_dir.glob("learners/*/podcasts/*"))


@pytest.fixture
def desk(tmp_path):
    reader = tmp_path / "reader"
    reader.mkdir()
    (reader / "read.py").write_text(READER)
    voice = Narrator(tmp_path, command=[sys.executable, str(reader / "read.py"), str(reader)])
    app = hosted_app(tmp_path / "pilot", narrator=voice)
    with TestClient(app, base_url=LOCAL_ORIGIN) as client:
        enroll_everyone(app)
        publish(client)
        yield Desk(client, reader)


def until(true, seconds=15):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.02)


def test_a_checked_bundle_is_read_aloud_for_its_own_resident(desk, monkeypatch):
    said = [{"word": "masking", "sounds_like": "MAS king"}]
    flag = make_flag(desk.client)
    pending = start(desk.client, flag).json()
    submit(desk.client, flag, answer(pending, pronunciations=said))
    assert desk.listen(flag).status_code == 404 and not desk.started()  # Nothing unchecked is read aloud.
    assert check(desk.client, flag).json() == {"status": "ready"}
    until(lambda: desk.audio(flag) == "ready")
    heard = desk.listen(flag)
    assert heard.status_code == 200 and heard.headers["content-type"] == "audio/mpeg"
    assert heard.headers["cache-control"] == "no-store"
    assert json.loads(heard.content) == {"lines": spoken_lines(script()), "pronunciations": said}
    assert len(desk.started()) == 1  # Asking again does not make it again.
    assert desk.listen(flag, "peer").status_code == 404
    assert desk.listen(flag, "faculty").status_code == 403
    # The assistant gets the script. The recording is for the browser.
    monkeypatch.setattr(desk.client.app.state.token_resolver, "is_desk_token", lambda token: False)
    assert desk.audio(flag) == "ready" and desk.listen(flag).status_code == 403


@pytest.mark.parametrize("change", ["clear", "reword", "address", "delete"])
def test_a_recording_goes_when_its_bundle_does(desk, change):
    pilot, h = desk.client, auth("learner")
    flag, other = make_flag(pilot), make_flag(pilot, topic="Another topic")
    for each in (flag, other):
        ready_bundle(pilot, each)
        until(lambda each=each: desk.audio(each) == "ready")
    assert len(desk.recordings()) == 2
    if change == "clear":
        assert pilot.post(flag + "/clear", headers=h, json={}).status_code == 200
    elif change == "reword":
        assert pilot.patch(flag, headers=h, json={"text": "Why does masking matter?"}).status_code == 200
    elif change == "address":
        assert pilot.patch(flag, headers=h, json={"status": "addressed"}).status_code == 200
    else:
        assert pilot.delete(flag, headers=h).status_code == 204
    assert len(desk.recordings()) == 1 and desk.audio(other) == "ready"
    assert desk.listen(flag).status_code in {404, 409}


def test_a_recording_stays_until_a_newer_bundle_has_passed(desk):
    pilot, flag = desk.client, make_flag(desk.client)
    ready_bundle(pilot, flag)
    until(lambda: desk.audio(flag) == "ready")
    old, = desk.recordings()
    assert submit(pilot, flag, answer(start(pilot, flag).json(), podcast_script=script(700))).json()["status"] == "needs_check"
    assert desk.recordings() == [old] and desk.audio(flag) == "ready" and desk.listen(flag).status_code == 200
    desk.pause()
    assert check(pilot, flag).json() == {"status": "ready"}
    assert desk.recordings() == [] and desk.audio(flag) == "preparing"
    desk.go_on()
    until(lambda: desk.audio(flag) == "ready")
    assert len(desk.recordings()) == 1 and json.loads(desk.listen(flag).content)["lines"] == spoken_lines(script(700))


def test_a_cleared_gap_is_read_again_without_a_recording(desk):
    pilot, h, flag = desk.client, auth("learner"), make_flag(desk.client)
    ready_bundle(pilot, flag)
    until(lambda: desk.audio(flag) == "ready")
    pilot.post(flag + "/clear", headers=h, json={})
    assert desk.audio(flag) == "unavailable" and read(pilot, flag)["podcast"]["script"] == spoken_lines(script())
    assert desk.listen(flag).status_code == 409 and not desk.recordings() and len(desk.started()) == 1  # No new one is made for it.
    pilot.patch(flag, headers=h, json={"status": "open"})
    until(lambda: desk.audio(flag) == "ready")


def test_a_first_topic_keeps_the_recording(desk):
    flag = make_flag(desk.client, topic=None)
    ready_bundle(desk.client, flag)
    until(lambda: desk.audio(flag) == "ready")
    assert desk.client.patch(flag, headers=auth("learner"), json={"topic": "Trial design"}).status_code == 200
    assert desk.listen(flag).status_code == 200 and len(desk.started()) == 1


def test_a_held_source_silences_the_recording(desk):
    doc = publish(desk.client, title="Blinding", chunks=[{"locator": "Part", "body": "Blinding of assessors limits detection bias."}])
    flag = make_flag(desk.client, "What does blinding of assessors do?", topic=None)
    ready_bundle(desk.client, flag)
    until(lambda: desk.audio(flag) == "ready")
    visibility(desk.client, doc, "held")
    assert read(desk.client, flag) == {"status": "outdated"} and desk.listen(flag).status_code == 404


def test_one_episode_at_a_time_and_a_cleared_gap_is_not_finished(desk):
    pilot = desk.client
    first, second, third = (make_flag(pilot, topic=topic) for topic in ("One", "Two", "Three"))
    desk.pause()
    for flag in (first, second, third):
        ready_bundle(pilot, flag)
    until(lambda: len(desk.started()) == 1)
    assert [desk.audio(flag) for flag in (first, second, third)] == ["preparing"] * 3 and not desk.recordings()
    assert desk.listen(first).status_code == 404
    pilot.post(second + "/clear", headers=auth("learner"), json={})  # Still waiting: never started.
    pilot.post(first + "/clear", headers=auth("learner"), json={})   # Being read: stopped.
    until(lambda: len(desk.started()) == 2)
    desk.go_on()
    until(lambda: desk.audio(third) == "ready")
    assert len(desk.started()) == 2 and [f.suffix for f in desk.recordings()] == [".mp3"]


def test_a_reading_that_ends_while_someone_asks_does_not_begin_again(desk, monkeypatch):
    looks = iter([False, True])  # Not there yet, and there a moment later.
    monkeypatch.setattr(narrator, "recording", lambda *_: SimpleNamespace(is_file=lambda: next(looks)))
    assert desk.client.app.state.narrator.state(desk.folder, "bundle") == "ready" and not desk.started()


def test_deleting_a_workspace_stops_the_reader_and_leaves_no_folder(desk):
    pilot, h = desk.client, auth("learner")
    flag, peers = make_flag(pilot), make_flag(pilot, actor="peer")
    desk.pause()
    ready_bundle(pilot, flag)
    ready_bundle(pilot, peers, "peer")
    until(lambda: len(desk.started()) == 1)
    pilot.app.state.token_resolver.revoke_all_for = lambda account: 1
    assert pilot.request("DELETE", "/api/workspace", headers=h, json={"confirm": "delete everything"}).status_code == 200
    until(lambda: len(desk.started()) == 2)  # The next resident's episode is not held up.
    desk.go_on()
    until(lambda: desk.audio(peers, "peer") == "ready")
    assert [path.name for path in (pilot.app.state.settings.data_dir / "learners").iterdir()] == ["private_peer"]


def test_a_failed_reading_is_quiet_reported_and_not_repeated(desk, caplog, capfd):
    (desk.folder / "fail").touch()
    flag = make_flag(desk.client)
    with caplog.at_level(logging.DEBUG):
        ready_bundle(desk.client, flag)
        until(lambda: desk.audio(flag) == "unavailable")
    assert [r.getMessage() for r in caplog.records if r.name == "vademecum.narrator"] == ["podcast_read outcome=ValueError"]
    out = capfd.readouterr()
    assert "masking masking" not in caplog.text + out.out + out.err
    assert read(desk.client, flag)["podcast"]["script"] == spoken_lines(script())  # The words are still there to read.
    assert desk.audio(flag) == "unavailable" and len(desk.started()) == 1 and not desk.recordings()


def test_a_failed_reading_is_tried_again_after_ten_minutes(desk, monkeypatch):
    now = SimpleNamespace(monotonic=lambda: now.seconds, seconds=0.0)
    monkeypatch.setattr(narrator, "time", now)
    (desk.folder / "fail").touch()
    flag = make_flag(desk.client)
    ready_bundle(desk.client, flag)
    for tries in (1, 2):
        until(lambda: desk.audio(flag) == "unavailable")
        now.seconds += 599
        assert {desk.audio(flag) for _ in range(5)} == {"unavailable"} and len(desk.started()) == tries
        now.seconds += 1
        if tries == 2:
            (desk.folder / "fail").unlink()
        assert desk.audio(flag) == "preparing"
    until(lambda: desk.audio(flag) == "ready")
    assert len(desk.started()) == 3 and desk.listen(flag).status_code == 200


def test_the_reader_never_repeats_the_script_in_an_error(monkeypatch, capsys, tmp_path):
    def broken(voices, episode, target):
        raise RuntimeError(f"cannot say {episode['lines']}")

    monkeypatch.setattr(speech, "read_aloud", broken)
    monkeypatch.setattr(narrate.os, "nice", lambda step: None)
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps({"lines": ["privateword"]})))
    assert narrate.main([str(tmp_path), str(tmp_path / "out.mp3")]) == 1
    out = capsys.readouterr()
    assert out.out == "RuntimeError\n" and out.err == ""
