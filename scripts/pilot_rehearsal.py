"""A year of the hosted pilot in a few minutes, with invented people and texts. Started by pilot_demo.py --rehearse.

150 residents use the desk, twelve of them with an assistant as well. Both services stop and start again, a copy is
made while residents write, three people leave, and the copy is restored. All of it stays on this computer, in one
temporary folder. The times are observations for this computer. Only correctness determines pass or fail, as long as
every request is answered within a minute.
"""

from __future__ import annotations

import importlib.util
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import traceback
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, redirect_stdout
from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from types import ModuleType

import httpx
from vademecum.db import COMMON_DATABASE_FILENAME, connect
from vademecum.storage import membership

from scripts.backup_format import seal_stream, verified_archive
from scripts.pilot_demo import (
    CORRECTION,
    NOTE,
    QUOTE,
    ROOT,
    Account,
    Assistant,
    Demo,
    Unmet,
    assistant_builds,
    listeners,
    longest,
    publish,
    require,
    seed,
    services,
)

AT_ONCE = 12
TURNS = 80                                       # Of a podcast of 20 minutes, the longest there is.
# Every line of the longest bundle: its statements, its cards and its podcast.
LINES = [f"{kind}{n}" for kind, last in (("S", 16), ("C", 12), ("P", 2 * TURNS)) for n in range(1, last + 1)]
# "Feedback" alone stands in all 10,000 workshop passages, and a build compares every passage that has the word.
ASKED = ["recall", "recall before feedback", "retrieval practice", "self testing", "study habits"]
CLOSED = ("/api/flags", "/api/pilot/gaps?page=0", "/api/learning-plan", "/api/learner-profile", "/api/arxive")
DURING = "Written during the copy"


@dataclass
class Year:
    """What one part leaves for the next."""

    folder: Path
    pair: tuple[socket.socket, socket.socket]
    web: httpx.Client                            # The connections of the assistants' own servers.
    copies: ModuleType                           # deploy/vm/backup.py
    running: ExitStack
    delivery: Path = field(init=False)
    test_key: bytes = field(default_factory=lambda: secrets.token_bytes(32), init=False, repr=False)
    demo: Demo = field(init=False)
    directors: list[Account] = field(init=False)
    residents: list[Account] = field(init=False)
    visitor: Account = field(init=False)
    assistants: dict[Account, Assistant] = field(init=False)
    half_done: list[tuple[dict, str]] = field(init=False)           # What each assistant can still answer after the restart.
    kept: dict[Account, dict] = field(init=False)                   # Everyone's records when the copy was begun,
    sources: list[dict] = field(init=False)                         # the library then,
    written: dict[Account, tuple[int, int]] = field(init=False)     # and how many notes the copy may hold, at least and at most.
    left: list[Account] = field(init=False)

    def start(self, records: str) -> None:
        self.demo = self.running.enter_context(services(self.folder / records, self.pair, synthetic=True))

    def stop(self) -> None:
        self.running.close()

    def everyone(self) -> list[Account]:
        return [*self.residents, self.visitor]

    def others(self) -> tuple[list[Account], list[Assistant]]:
        """Everyone who has not left, and their assistants."""
        here = [account for account in self.everyone() if account not in self.left]
        return here, [app for account, app in self.assistants.items() if account in here]


# --- the parts -----------------------------------------------------------------------------


def residents(year: Year) -> str:
    """Everyone flags a gap, builds, reads and clears it, and meets nothing of anyone else's."""
    year.start("records")                        # Here, so that a failed start names a part as well.
    demo = year.demo
    year.directors = [seed(demo), seed(demo, "south")]
    year.residents = [demo.enroll("north", f"resident-{n:03d}") for n in range(150)]
    year.visitor = demo.enroll("south", "visitor")

    def journey(account: Account) -> tuple[str, str]:
        with demo.desk(account) as desk:
            goal = "Personal goal " + account.handle
            desk.post("/api/learning-plan/items", json={"title": goal}).raise_for_status()
            plan = desk.get("/api/learning-plan").raise_for_status().json()
            require([item["title"] for item in plan["items"] if item["origin"] == "resident"] == [goal],
                    "a plan has the goals of its own resident only")
            require(len(plan["items"]) == 4, "a plan has the program's three objectives")
            flag = desk.post("/api/flags", json={
                "text": "Recall before feedback", "topic": "Private " + account.handle,
            }).raise_for_status().json()
            require(desk.get("/api/flags").raise_for_status().json() == [flag], "a resident sees their own gaps only")
            path = "/api/flags/" + flag["id"]
            expected = "South" if account == year.visitor else "North"
            pending = assistant_builds(desk, path, expected)
            bundle = desk.get(path + "/bundle").raise_for_status().json()
            require(bundle["status"] == "ready" and "Not reviewed by faculty" in bundle["label"]
                    and [line["source"] for line in bundle["explanation"]] == [expected + " teaching seminar", None],
                    "a bundle names its own site's source and says that no faculty reviewed it")
            require(desk.get("/api/knowledge/search?q=recall").status_code == 404, "a resident cannot search the library")
            receipt = desk.post(path + "/clear", json={}).raise_for_status().json()
            require(receipt["cleared"], "a gap is cleared")
            entries = desk.get("/api/arxive").raise_for_status().json()["entries"]
            require(len(entries) == 1 and entries[0]["title"] == flag["topic"], "the archive has the resident's own cleared gap only")
            require(desk.get("/api/director/sources").status_code == 403
                    and desk.get("/api/director/proposals").status_code == 403, "a resident cannot use a director's pages")
            return flag["id"], pending["turn"]

    flags, turns = zip(*at_once(journey, year.residents), strict=True)
    require(len(set(flags)) == len(set(turns)) == 150, "every gap and every build has an id of its own")
    control = journey(year.visitor)
    require(control[1] not in turns, "a build of the second site has an id of its own")
    with demo.desk(year.directors[0], again=True) as desk:
        offered = desk.get("/api/director/proposals").raise_for_status().json()
        require([item["body"] for item in offered["waiting"]] == [NOTE] and not offered["added"],
                "150 identical notes reach the director once, and nothing else does")
        require(set(offered["waiting"][0]) == {"id", "kind", "body", "status", "created_on", "beside", "unsure"},
                "a note reaches the director with its text, source and date only")
    with demo.desk(year.residents[0], again=True) as first:
        require(first.get("/api/flags/" + flags[1]).status_code == 404, "another resident's gap is not found")
        require(first.get("/api/flags/" + control[0]).status_code == 404, "a gap of another site is not found")
        with closing(connect(demo.root / COMMON_DATABASE_FILENAME)) as common:
            membership.set_status(common, site_id="north", status="suspended")
            require(first.get("/api/flags").status_code == 403, "a suspended site is closed")
            membership.set_status(common, site_id="north", status="active")
            require(first.get("/api/flags").status_code == 200, "a site is open again after its suspension")
    return "150 residents and a visitor from another site each built and cleared a gap. One shared note reached the director."


def library(year: Year) -> str:
    """Full, partial and missing coverage while twelve residents start builds at once."""
    demo = year.demo
    with demo.desk(year.directors[0], again=True) as desk:
        for number in range(100):
            publish(desk, f"Workshop {number:03}", [{
                "locator": f"Exercise {k}",
                "body": f"Exercise series{number:03} skill{k:03}. Check the comparison, write down one "
                        "observation and record the steps before looking at feedback.",
            } for k in range(100)])
        examples = [{
            "question": f"series{j:03} skill{j:03} feedback",
            "expected": {"title": f"Workshop {j:03}", "version": 1, "locator": f"Exercise {j}"},
        } for j in range(50)]
        results = desk.post("/api/director/reference-check", json={"examples": examples}).raise_for_status().json()["results"]
        require(len(results) == 50 and all(r["passed"] and r["rank"] == 1 for r in results), "each of 50 known places is found first")

    def flag(account: Account) -> dict[str, tuple[list[str], str]]:
        expected = {}
        with demo.desk(account, again=True) as desk:
            for j in range(20):
                phrase = f"series{j:03} skill{j:03} feedback"
                question = (phrase, phrase + " unanswered", phrase + " series099", f"unlisted{j}")[j % 4]
                gap = desk.post("/api/flags", json={"text": question}).raise_for_status().json()
                # Twelve words, as an assistant sends them. The first text answers the first word that has one.
                words = [question, *(f"series{k:03} skill{k:03}" for k in range(j + 1, j + 12))]
                expected[gap["id"]] = words, f"Workshop {j if j % 4 < 3 else j + 1:03}"
        return expected

    def build(account: Account) -> list[float]:
        timings = []
        with demo.desk(account, again=True) as desk:

            def timed(request) -> dict:
                before = time.monotonic()
                reply = request().raise_for_status().json()
                timings.append(time.monotonic() - before)
                return reply

            page = timed(lambda: desk.get("/api/pilot/gaps?page=0"))
            require({item["flag"]["id"]: item["bundle"] for item in page["items"]} == dict.fromkeys(flagged[account], "none")
                    and not page["more"], "a page has the resident's own 20 open gaps, none with a bundle yet")
            for gap, (words, title) in flagged[account].items():
                found = timed(lambda: desk.post(f"/api/flags/{gap}/bundle/start", json={"words": words}))  # noqa: B023
                require(found["sources"][0]["title"] == title, "a build begins with the text that answers its first word")
        return timings

    readers = year.residents[:AT_ONCE]
    flagged = dict(zip(readers, at_once(flag, readers), strict=True))
    timings = [seconds for each in at_once(build, readers) for seconds in each]
    return (f"10,000 more passages, 50 reference checks and {len(readers) * 20} builds by {len(readers)} residents at once. "
            f"A request took {median(timings):.2f} s in the middle and {max(timings):.2f} s at most.")


def assistants(year: Year) -> str:
    """Twelve apps sign in at once and build at once. Each leaves two bundles half done for the restart."""
    with year.demo.desk(year.directors[0], again=True) as desk:   # Long texts, so that a build fills its result.
        days = " ".join(
            f"On day {n} write down what you remember, read the feedback, and note one thing you left out." for n in range(1, 61))
        publish(desk, "Handbook of study habits", [{
            "locator": f"Chapter {n}", "body": f"{QUOTE} Recall, feedback and self testing, week {n}. {days}"} for n in range(1, 13)])
    year.assistants = {account: Assistant(year.web, year.demo.url + "/mcp", account) for account in year.residents[12:24]}
    apps = list(year.assistants.values())

    def evening(app: Assistant) -> tuple[dict, str]:
        """One bundle from beginning to end, the texts for a second, and a third up to the answer to its check."""
        app.call("set_learning_profile", preferences="One example for each point.", podcast_minutes=20)
        readings = {}
        for name in ("First", "Second", "Third"):
            flag = app.twice("flag_knowledge_gap", text="Recall before feedback", topic=f"{name} gap of {app.account.handle}",
                             words=ASKED)
            require(flag["saved"] and flag["data"]["status"] == "ready_to_build" and flag["data"]["sources"],
                    "saving a gap starts its reading even when the first reply is lost")
            app.gaps.append(flag["id"])
            readings[flag["id"]] = flag["data"]
        own_gaps(app)
        first, second, third = app.gaps
        bundle = longest(readings[first], TURNS)
        app.write(first, bundle)
        saved = records(year, app.account)
        app.call("submit_gap_bundle", flag_id=first, **bundle)
        require(records(year, app.account) == saved, "a bundle whose reply was lost is not built a second time")
        answer = {"flag_id": first, "turn": app.check(first, LINES), "corrections": [CORRECTION], "missing": []}
        require(app.call("submit_gap_bundle_check", **answer)["status"] == "needs_check",
                "a corrected line is not shown before it was read again")
        # An app that got no reply sends them again, is told that they were taken, and starts the check again.
        require(not app.use("submit_gap_bundle_check", **answer)[0], "corrections are taken once")
        app.answer(first, app.check(first, ["S1", "C3"]))
        app.write(third, longest(readings[third], TURNS))
        return readings[second], app.check(third, LINES)

    at_once(Assistant.connect, apps)
    year.half_done = at_once(evening, apps)
    one, other = apps[:2]
    before = own_gaps(other)
    for tool, more in {"get_gap_bundle": {}, "build_gap_bundle": {"words": ASKED}, "check_gap_bundle": {},
                       "update_flag": {"text": "Another question"}, "clear_gap": {}}.items():
        refused = one.use(tool, flag_id=other.gaps[0], **more)
        require(not refused[0] and refused == one.use(tool, flag_id="kgf_0", **more),
                "another resident's gap looks like one that does not exist")
    require(own_gaps(other) == before, "a refused request changes nothing")
    return (f"{len(apps)} signed in and built at once, each for its own resident. One was refused another's gap. "
            f"The longest result had {max(app.largest for app in apps):,} bytes.")


def restart(year: Year) -> str:
    """Whoever was signed in or in the middle of a bundle goes on where they were."""
    apps = list(year.assistants.values())
    before = [bundles(tables) for tables in at_once(lambda app: records(year, app.account), apps)]
    began = time.monotonic()
    year.stop()
    year.start("records")
    away = time.monotonic() - began

    def go_on(app: Assistant, half_done: tuple[dict, str]) -> None:
        own_gaps(app)
        (_, second, third), (texts, turn) = app.gaps, half_done
        app.answer(third, turn)
        app.write(second, longest(texts, TURNS))
        app.answer(second, app.check(second, LINES))
        app.renew()

    at_once(go_on, apps, year.half_done)
    year.kept = dict(zip(year.everyone(), at_once(lambda account: records(year, account), year.everyone()), strict=True))
    for app, old in zip(apps, before, strict=True):
        now = bundles(year.kept[app.account])
        require(now.keys() == {gap["id"] for gap in own_gaps(app)} and old.items() <= now.items(),
                "each gap has one bundle, and none was built twice")
    year.sources = shelves(year)
    return (f"Both services were away for {away:.1f} s. {len(year.kept) + len(year.directors)} browsers and {len(apps)} assistants went on "
            f"without a new sign-in, and {2 * len(apps)} answers from before were taken.")


def copy(year: Year) -> str:
    """A copy is made while twelve residents write."""
    writers = year.residents[24:36]
    begun, done, over = dict.fromkeys(writers, 0), dict.fromkeys(writers, 0), threading.Event()

    def write(account: Account) -> None:
        with year.demo.desk(account, again=True) as desk:
            while not over.wait(0.02):
                begun[account] += 1
                desk.post("/api/flags", json={"text": f"{DURING} {begun[account]}"}).raise_for_status()
                done[account] += 1

    with ThreadPoolExecutor(max_workers=len(writers)) as pool:
        writing = [pool.submit(write, account) for account in writers]
        try:
            while not all(done.values()) and not any(one.done() for one in writing):
                time.sleep(0.01)
            least = dict(done)
            began = time.monotonic()
            packed = year.copies.make()
            seconds = time.monotonic() - began
            year.written = {account: (least[account], begun[account]) for account in writers}
        finally:
            over.set()
        for one in writing:
            one.result()
    require(all(least < most for least, most in year.written.values()), "residents write while the copy is made")
    with tarfile.open(packed) as pack:
        databases = [name for name in pack.getnames() if name.endswith(".sqlite3")]
    require(len(databases) == len([*(year.folder / "records").rglob("*.sqlite3")]), "a copy has every database")
    year.delivery = year.folder / (packed.name + ".sealed")
    with packed.open("rb") as archive, year.delivery.open("xb") as output:
        seal_stream(year.test_key, packed.name, archive, output)
    return (f"{len(databases)} databases in {seconds:.1f} s, sealed with a disposable key, "
            f"while {len(writers)} residents saved {sum(most - least for least, most in year.written.values())} gaps.")


def leave(year: Year) -> str:
    """One whose access ends, one who deletes everything, and one whom the operator removes. The others notice nothing."""
    demo, folder = year.demo, year.folder / "records"
    year.left = ended, deleted, removed = list(year.assistants)[:3]
    others, apps = year.others()
    before = dict(zip(others, at_once(lambda account: records(year, account), others), strict=True))
    require(all(traces(folder, account) == {"learners", "mcp"} for account in year.left), "a resident's records and sign-in are found")

    operator("member-status", "--handle", ended.handle, "graduated")
    require(shut_out(year, ended), "whoever has left is signed out at once, in the browser and in their assistant")
    with demo.desk(ended) as desk:
        require(desk.get("/api/pilot/access").json()["ended"], "the desk says that the access has ended")
        app = year.assistants[ended]
        gap = {"flag_id": app.gaps[0]}
        path = f"/api/flags/{app.gaps[0]}/bundle"
        refused = [desk.post("/api/flags", json={"text": "One more"}), desk.post(path + "/start", json={"words": ASKED}),
                   *map(desk.get, (path, *CLOSED))]
        require(all(reply.status_code == 403 and reply.json()["error"]["code"] == "access_ended" for reply in refused),
                "whoever has left can only download and delete")
        app.sign_in()
        for tool, more in {"list_flags": {}, "get_gap_bundle": gap, "build_gap_bundle": {**gap, "words": ASKED}}.items():
            done, said = app.use(tool, **more)
            require(not done and said.endswith(refused[0].json()["error"]["message"]), "whoever has left gets nothing through an assistant")
        page = desk.get("/api/workspace/export?format=page").raise_for_status().text
        require(records(year, ended) == year.kept[ended] and ended.handle in page, "whoever has left can download all of it")
    erase(year, ended)
    erase(year, deleted)
    require(traces(folder, ended) == traces(folder, deleted) == {"mcp"}, "a deletion leaves only the sign-in")

    year.stop()
    operator("remove", "--handle", removed.handle)
    year.start("records")
    require(shut_out(year, removed) and traces(folder, removed) == set(), "a removal leaves nothing")
    gone(year)

    after = dict(zip(others, at_once(lambda account: records(year, account), others), strict=True))
    require(after == before and shelves(year) == year.sources, "the others and the library are as before, without a new sign-in")
    at_once(own_gaps, apps)
    at_once(Assistant.renew, apps)
    return ("One whose access ended, one who deleted everything and one who was removed. "
            f"{len(others)} others and {len(apps)} assistants stayed signed in, and no record of theirs changed.")


def restored(year: Year) -> str:
    """The copy takes the place of the records in a second folder. Everyone finds what they had when it was made."""
    folder = year.folder / "restored"
    year.stop()
    shutil.copytree(year.folder / "records", folder)     # What a restore on the machine finds, with the marks of who left.
    year.copies.DATA = folder
    # Exercise the retrieved delivery. The original local archive is deliberately left alone.
    retrieved = year.folder / year.delivery.name.removesuffix(".sealed")
    with (
        year.delivery.open("rb") as source,
        verified_archive(year.test_key, retrieved.name, source, directory=year.folder) as archive,
        retrieved.open("xb") as output,
    ):
        shutil.copyfileobj(archive, output)
    require(year.copies.digest(retrieved) == year.copies.digest(year.copies.copies()[-1]), "the encrypted copy reopens exactly")
    with redirect_stdout(StringIO()):
        for _ in range(2):                               # The second one has to know as well who left since the copy.
            year.copies.restore(retrieved)
    year.start("restored")
    everyone = [*year.directors, *year.everyone()]
    require(all(at_once(lambda account: shut_out(year, account), everyone)), "a restore signs everyone out")

    def come_back(account: Account) -> int:
        with year.demo.desk(account) as desk:
            found = records(year, account)
            gaps = found.get("knowledge_gap_flags", [])
            during = [gap for gap in gaps if gap["text"].startswith(DURING)]
            require({**found, "knowledge_gap_flags": [gap for gap in gaps if gap not in during]} == year.kept[account],
                    "everyone's records are those from the time of the copy")
            least, most = year.written.get(account, (0, 0))
            require([gap["text"] for gap in during] == [f"{DURING} {n + 1}" for n in range(len(during))] and least <= len(during) <= most,
                    "what was written before the copy is in it, and nothing from after it")
            for bundle in found["gap_bundles"]:
                shown = desk.get(f"/api/flags/{bundle['flag_id']}/bundle").raise_for_status().json()
                require(shown["status"] == "ready" and len(shown["podcast"]["script"]) == len(bundle["podcast_script"]),
                        "every bundle opens")
            return len(found["gap_bundles"])

    others, apps = year.others()
    opened = sum(at_once(come_back, others))
    for director in year.directors:
        with year.demo.desk(director):
            pass
    require(shelves(year) == year.sources, "every source opens, as it was at the time of the copy")
    require([traces(folder, account) for account in year.left] == [{"mcp"}, {"mcp"}, set()],
            "a restore does not bring back what was deleted since the copy")
    gone(year)
    at_once(Assistant.sign_in, apps)             # The copy knows them. Nobody has to add Vademecum to an app again.
    at_once(own_gaps, apps)
    year.stop()
    return (f"{len(others)} residents, {len(year.directors)} directors and {len(apps)} assistants signed in again. {opened} bundles and "
            f"{sum(map(len, year.sources))} sources opened, as at the time of the copy. What was deleted since stayed deleted.")


# --- what several parts need ---------------------------------------------------------------


def at_once(work: Callable, *people: Iterable) -> list:
    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        return list(pool.map(work, *people))


def records(year: Year, account: Account) -> dict:
    """What this person can download, without the time of the download. Their browser goes on with its last sign-in."""
    with year.demo.desk(account, again=True) as desk:
        return desk.get("/api/workspace/export").raise_for_status().json()["tables"]


def own_gaps(app: Assistant) -> list[dict]:
    """In every topic of the rehearsal stands the handle of the resident it belongs to."""
    gaps = app.call("list_flags", limit=500)["items"]
    require(len(gaps) == len(app.gaps) + 1 and all(app.account.handle in gap["topic"] for gap in gaps),     # One is from the desk.
            "an assistant sees the gaps of its own resident, all of them and no other")
    return gaps


def bundles(tables: dict) -> dict[str, str]:
    """The one bundle of each gap. While a second is not finished yet, a gap has two."""
    found = {row["flag_id"]: row["id"] for row in tables["gap_bundles"]}
    require(len(found) == len(tables["gap_bundles"]), "a gap has one bundle")
    return found


def shelves(year: Year) -> list[dict]:
    """Every source of each site, opened by its director."""
    found = []
    for director in year.directors:
        with year.demo.desk(director, again=True) as desk:
            path = "/api/director/sources"
            found.append({source["id"]: desk.get(f"{path}/{source['id']}").raise_for_status().json()
                          for source in desk.get(path).raise_for_status().json()})
    return found


def operator(*arguments: str) -> None:
    """A command as ./scripts/host.sh gives it inside the machine."""
    done = subprocess.run([sys.executable, "-m", "vademecum.pilot", "--site", "north", *arguments], capture_output=True, check=False)
    require(done.returncode == 0, "the operator's command is carried out")


def shut_out(year: Year, account: Account) -> bool:
    """Neither the browser nor the assistant can go on with its last sign-in."""
    with year.demo.desk(account, again=True) as desk:
        app = year.assistants.get(account)
        return desk.get("/api/pilot/access").status_code == 401 and (app is None or app.shut_out())


def erase(year: Year, account: Account) -> None:
    with year.demo.desk(account, again=True) as desk:
        desk.request("DELETE", "/api/workspace", json={"confirm": "delete everything"}).raise_for_status()
    require(shut_out(year, account), "whoever deletes everything is signed out")


def gone(year: Year) -> None:
    """The first two can sign in and find nothing, and the first is still told that the access has ended. The third cannot."""
    for account, over in zip(year.left[:2], (True, False), strict=True):
        with year.demo.desk(account) as desk:
            require(desk.get("/api/pilot/access").json()["ended"] is over, "whoever has left is told so, and nobody else")
            require(records(year, account).keys() == {"app_state"},             # Two settings that every new workspace has.
                    "whoever deleted everything finds an empty workspace")
    try:
        with year.demo.desk(year.left[2]):
            pass
    except Unmet:
        return
    raise Unmet("whoever was removed cannot sign in")


def traces(folder: Path, account: Account) -> set[str]:
    """Where a resident's handle still stands. It is in every topic and goal of theirs.

    Another process looks, because a process that opens and closes the file of a running database ends its own locks on it.
    """
    found = subprocess.run(["grep", "-rlF", account.handle, "."], cwd=folder, capture_output=True, text=True, check=False)
    return {Path(name).parts[0] for name in found.stdout.splitlines()}


# --- the report ----------------------------------------------------------------------------


FailureReport = Callable[[str, BaseException], None]


def report_failure(name: str, error: BaseException) -> None:
    print(f"{name} failed. Expected: {expected(error)}", file=sys.stderr, flush=True)


def part(name: str, work: Callable[[Year], str], year: Year, *, failure: FailureReport = report_failure) -> None:
    """One line for each part. A failure names the part and what was expected, never a record."""
    began = time.monotonic()
    try:
        done = work(year)
    except (Exception, SystemExit) as error:  # noqa: BLE001 - whatever it is, the report says where, and no more
        failure(name, error)
        raise SystemExit(1) from None
    print(f"{name}, {time.monotonic() - began:.0f} s: {done}", flush=True)


def expected(error: BaseException) -> str:
    """The words of `require`. Any other error may carry a record, so of it only the kind and the place are said."""
    if isinstance(error, Unmet):
        return str(error)
    if isinstance(error, SystemExit):            # The program for copies says in its own words why it stops.
        kind = f'"{error}"'
    elif isinstance(error, httpx.TimeoutException):
        kind = "wait of over a minute (this computer may be too busy)"
    else:
        kind = f"status {error.response.status_code}" if isinstance(error, httpx.HTTPStatusError) else type(error).__name__
    place = [step for step in traceback.extract_tb(error.__traceback__) if Path(step.filename).parent.name == "scripts"][-1]
    return f"no {kind} at line {place.lineno} of {Path(place.filename).name}"


def hosted_copies(folder: Path) -> ModuleType:
    """The program that makes and restores copies on the hosted machine, set to the folders of this rehearsal."""
    spec = importlib.util.spec_from_file_location("hosted_copies", ROOT / "deploy/vm/backup.py")
    copies = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copies)
    copies.DATA, copies.COPIES, copies.PYTHON = folder / "records", folder / "copies", sys.executable
    copies.COPIES.mkdir()
    return copies


def rehearse(*, failure: FailureReport = report_failure) -> None:
    print("Rehearsing a year with 150 invented residents.", flush=True)
    began = time.monotonic()
    with TemporaryDirectory(prefix="vademecum-demo-") as temporary, listeners() as pair, \
            httpx.Client(timeout=60, trust_env=False) as web, ExitStack() as running:
        folder = Path(temporary)
        # What the hosted machine tells its commands, and that there is no settings file of a personal copy.
        os.environ.update({
            "VADEMECUM_DATA_DIR": str(folder / "records"), "VADEMECUM_TENANCY": "multi", "VADEMECUM_MODEL_PROVIDER": "host",
            "VADEMECUM_PILOT_ENABLED": "true", "VADEMECUM_SETTINGS_FILE": str(folder / "none")})
        year = Year(folder, pair, web, hosted_copies(folder), running)
        for name, work in (("Residents", residents), ("Library", library), ("Assistants", assistants), ("Restart", restart),
                           ("Copy", copy), ("People who leave", leave), ("Restored copy", restored)):
            part(name, work, year, failure=failure)
    print(f"All of it passed in {time.monotonic() - began:.0f} s. The temporary folder is removed.")
