"""The report of the rehearsal: one line for each part, and of a failure the part and what was expected, never a record."""

import os
import re
import signal
import sys
from unittest.mock import patch

import httpx
import pytest

from scripts import pilot_demo
from scripts import pilot_rehearsal as rehearsal

RECORD = "Recall before feedback, asked by resident-012"


def missing(year):
    rehearsal.require(year is not None, "a gap has one bundle")


def refused(year):
    httpx.Response(500, text=RECORD, request=httpx.Request("GET", "http://127.0.0.1/" + RECORD)).raise_for_status()


def late(year):
    raise httpx.ReadTimeout(RECORD)


def broken(year):
    return {}[RECORD]


def stopped(year):
    raise SystemExit("This copy is incomplete or changed.")


def test_a_part_that_passes_is_one_line_with_its_time(capsys):
    rehearsal.part("Copy", lambda year: f"{year} databases.", 153)
    assert capsys.readouterr() == ("Copy, 0 s: 153 databases.\n", "")


@pytest.mark.parametrize(("work", "expected"), [
    (missing, "a gap has one bundle"),
    (refused, r"no status 500 at line \d+ of pilot_rehearsal\.py"),
    (late, r"no wait of over a minute \(this computer may be too busy\) at line \d+ of pilot_rehearsal\.py"),
    (broken, r"no KeyError at line \d+ of pilot_rehearsal\.py"),
    (stopped, r'no "This copy is incomplete or changed\." at line \d+ of pilot_rehearsal\.py'),
])
def test_a_failure_names_the_part_and_what_was_expected_and_no_record(work, expected, capsys):
    with pytest.raises(SystemExit) as stop:
        rehearsal.part("Restart", lambda year: rehearsal.at_once(work, [year]), None)
    assert stop.value.code == 1
    said = capsys.readouterr()
    assert said.out == "" and re.fullmatch(f"Restart failed\\. Expected: {expected}\n", said.err)


def test_services_that_do_not_start_fail_the_first_part(monkeypatch, capsys):
    monkeypatch.setattr(rehearsal, "services", lambda *_, **__: rehearsal.require(False, "both services start"))
    with patch.dict(os.environ), pytest.raises(SystemExit) as stop:
        rehearsal.rehearse()
    assert stop.value.code == 1 and capsys.readouterr().err == "Residents failed. Expected: both services start\n"


def test_ctrl_c_ends_in_two_sentences_and_a_second_one_does_not_cut_off_the_clean_up(monkeypatch, capsys):
    cleaned = []

    def rehearse():
        ctrl_c = signal.getsignal(signal.SIGINT)
        try:
            ctrl_c(signal.SIGINT, None)
        finally:
            ctrl_c(signal.SIGINT, None)
            cleaned.append(True)

    monkeypatch.setattr(rehearsal, "rehearse", rehearse)
    monkeypatch.setattr(sys, "argv", ["pilot_demo.py", "--rehearse"])
    monkeypatch.setattr(sys, "path", [*sys.path])
    before = signal.getsignal(signal.SIGINT)
    try:
        with pytest.raises((SystemExit, KeyboardInterrupt)) as stop:
            pilot_demo.main()
    finally:
        signal.signal(signal.SIGINT, before)
    assert cleaned and str(stop.value) == "Stopped. The temporary folder is removed."
    assert capsys.readouterr() == ("", "Stopping. This can take up to a minute.\n")
