"""Disposable hosted pilot on two loopback ports. Never opens a configured data directory."""

from __future__ import annotations

import argparse
import secrets
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

import httpx
import uvicorn
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.db import COMMON_DATABASE_FILENAME, connect
from vademecum.storage import membership
from vademecum_mcp.api_client import ApiClient
from vademecum_mcp.auth.store import AccessStore
from vademecum_mcp.config import McpSettings
from vademecum_mcp.server import build_http_app

LOCAL = "127.0.0.1"
DIST = Path(__file__).resolve().parents[1] / "apps/web/dist"


@dataclass(frozen=True)
class Account:
    handle: str
    passphrase: str = field(repr=False)


@dataclass
class Demo:
    url: str
    root: Path
    store: AccessStore

    def site(self, site: str, label: str) -> None:
        with closing(connect(self.root / COMMON_DATABASE_FILENAME)) as db:
            membership.create_site(db, site, label)

    def enroll(self, site: str, handle: str, role: str = "resident") -> Account:
        account = Account(handle, secrets.token_urlsafe(16))
        actor = self.store.redeem_invite(
            code=self.store.create_invite(), handle=handle, passphrase=account.passphrase,
        )
        with closing(connect(self.root / COMMON_DATABASE_FILENAME)) as db:
            membership.enroll(db, account=actor, site_id=site, role=role, through=datetime.now(UTC).date() + timedelta(days=7))
        return account

    @contextmanager
    def desk(self, account: Account):
        with httpx.Client(base_url=self.url, headers={"Origin": self.url}, timeout=60, trust_env=False) as session:
            reply = session.post("/login", data={"handle": account.handle, "passphrase": account.passphrase})
            require(reply.status_code == 303, "A synthetic sign-in failed")
            profile = session.get("/api/pilot/access").raise_for_status()
            session.headers["x-vademecum-view"] = profile.headers["x-vademecum-view"]
            yield session


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


@contextmanager
def serve(app, sock):
    server = uvicorn.Server(uvicorn.Config(
        app, host=LOCAL, port=sock.getsockname()[1], access_log=False, log_level="error",
        proxy_headers=False, timeout_graceful_shutdown=10,
    ))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 30
        while not server.started:
            require(thread.is_alive() and time.monotonic() < deadline, "The isolated server did not start")
            thread.join(0.05)
        yield
    finally:
        server.should_exit = True
        thread.join(15)
        require(not thread.is_alive(), "The isolated server failed to stop")


@contextmanager
def hosted():
    """Bind the listeners once. Shut down the gateway and API before removing synthetic data."""
    with TemporaryDirectory(prefix="vademecum-demo-") as temporary, local_servers(Path(temporary), synthetic=True) as demo:
        yield demo


@contextmanager
def local_servers(root: Path, *, synthetic: bool = False):
    """Loopback pair shared by the disposable demo and the director's local library."""
    with socket.socket() as internal, socket.socket() as web:
        internal.bind((LOCAL, 0))
        web.bind((LOCAL, 0))
        port, web_port = internal.getsockname()[1], web.getsockname()[1]
        url = f"http://{LOCAL}:{web_port}"
        settings = Settings(
            host=LOCAL, port=port, web_port=web_port, data_dir=root, tenancy="multi",
            model_provider="host", pilot_enabled=True, literature_enabled=False,
            cases_enabled=False, sources_folder_enabled=False, parent_pid=None, review_topics_enabled=synthetic,
        )
        gateway = McpSettings(
            host=LOCAL, port=port, data_dir=root, tenancy="multi", pilot_enabled=True,
            mcp_public_url=url, mcp_port=web_port, mcp_desk_dist=DIST, mcp_listen_all=False,
        )
        gateway.prepare()
        api = create_app(settings)
        api.state.synthetic_demo = synthetic
        with closing(AccessStore(gateway.access_db_path)) as store, serve(api, internal):
            client = ApiClient(gateway.api_base_url, timeout=60)
            with serve(build_http_app(gateway, client, store), web):
                yield Demo(url, root, store)


def seed(demo: Demo, site: str = "north") -> Account:
    """Publish through the same attributed two-step workflow the director uses."""
    demo.site(site, site.title() + " Teaching Program")
    director = demo.enroll(site, site + "-director", "director")
    with demo.desk(director) as desk:
        for title, terms in (
            ("Practice recall before feedback", "recall feedback"),
            ("Keep a prediction record", "prediction journal"),
            ("Describe a comparison group", "comparison group"),
        ):
            desk.post("/api/director/objectives", json={"title": title, "terms": terms}).raise_for_status()
        staged = desk.post("/api/director/sources", json={
            "title": site.title() + " teaching seminar", "source_kind": "note",
            "license": "institution_owned", "rights_confirmed": True,
            "attribution": "Original synthetic teaching example · training use only",
            "chunks": [
                {"locator": "Page 1", "body": "Try recall before reading feedback. Write your answer first, then compare it with the example."},
                {"locator": "Page 2", "body": "Write a prediction before looking at the result."},
            ],
        }).raise_for_status().json()
        desk.patch("/api/director/sources/" + staged["id"], json={
            "revision": staged["revision"], "status": "active",
        }).raise_for_status()
        objectives = desk.get("/api/director/objectives").raise_for_status().json()
        require({item["status"] for item in objectives} == {"all_terms", "partial", "none"}, "Unexpected coverage")
        checks = desk.post("/api/director/reference-check", json={"examples": [
            {"question": "Recall before feedback", "expected": {"title": staged["title"], "version": 1, "locator": "Page 1"}},
            {"question": "Prediction journal", "expected": {"title": staged["title"], "version": 1, "locator": "Page 2"}},
            {"question": "Comparison group", "expected": None},
        ]}).raise_for_status().json()
        require(all(item["passed"] for item in checks["results"]), "A faculty reference check failed")
    return director


NEW_STATEMENT = "Spacing the next attempt a day later strengthens recall."
NOTE = "Compare your answer with two examples, not with one."
WORDS = ["recall", "recall before feedback", "retrieval practice", "feedback", "self testing"]


def assistant_builds(desk: httpx.Client, path: str, site: str) -> dict:
    """The requests a resident's assistant makes for one flag. No model runs here."""
    pending = desk.post(path + "/bundle/start", json={"words": WORDS}).raise_for_status().json()
    sources = pending["sources"]
    require(pending["status"] == "ready_to_build" and sources
            and all(set(s) == {"handle", "title", "text"} and s["title"].startswith(site) for s in sources),
            "Unexpected material or cross-site access")
    quote = "Try recall before reading feedback."
    handle = next(s["handle"] for s in sources if quote in s["text"])
    built = desk.post(path + "/bundle", json={
        "turn": pending["turn"],
        "explanation": [
            {"text": "Answer from memory before you read the feedback.", "basis": "source", "handle": handle, "quote": quote},
            {"text": NEW_STATEMENT, "basis": "new"},
        ],
        "flashcards": [{"front": f"Sample prompt {n}", "back": "Recall first", "rests_on": [1]} for n in (1, 2, 3)],
        "podcast_script": [
            {"speaker": speaker, "text": text, "rests_on": [1]} for _ in range(16) for speaker, text in (
                ("A", "Close the handout and say what you remember before you read the feedback. Then compare "
                      "your answer with the example and note the one thing you left out."),
                ("B", "So the order matters. I try to recall it first, and only then do I look at the feedback."),
            )
        ],
        "pronunciations": [{"word": "recall", "sounds_like": "ree KAWL"}],
    }).raise_for_status().json()
    require(built["status"] == "needs_check" and desk.get(path + "/bundle").json() == {"status": "needs_check"},
            "A bundle was shown before its second check")
    check = desk.post(path + "/bundle/check/start", json={}).raise_for_status().json()
    fix = {"line": "C3", "why": "The answer is too short to learn from.", "back": "Recall first, then compare"}
    again = desk.post(path + "/bundle/check", json={"turn": check["turn"], "corrections": [fix], "missing": []}).raise_for_status().json()
    require(again["status"] == "needs_check" and desk.get(path + "/bundle").json() == {"status": "needs_check"},
            "A corrected line was shown before it was read again")
    check = desk.post(path + "/bundle/check/start", json={}).raise_for_status().json()
    require([line["line"] for line in check["lines"]] == ["S1", "C3"], "The second look has other lines than those that changed")
    desk.post(path + "/bundle/check", json={
        "turn": check["turn"], "corrections": [], "missing": [], "outdated": [{"handle": handle, "note": NOTE}]}).raise_for_status()
    return pending


def populate(demo: Demo) -> tuple[Account, Account]:
    director = seed(demo)
    resident = demo.enroll("north", "resident")
    with demo.desk(resident) as desk:
        desk.post("/api/learning-plan/items", json={"title": "Prepare for journal club"}).raise_for_status()
        for text, topic in (("Comparison group", "Trial design"), ("Prediction journal", "Study habits"),
                            ("Recall before feedback", "Learning methods")):
            flag = desk.post("/api/flags", json={"text": text, "topic": topic}).raise_for_status().json()
        # One sample bundle, so both desks have something to read without an assistant connected.
        assistant_builds(desk, "/api/flags/" + flag["id"], "North")
    return resident, director


def rehearse(demo: Demo) -> None:
    """An isolated workflow check. No learner credentials, bodies or requests are logged."""
    director = seed(demo)
    seed(demo, "south")
    peers = [demo.enroll("north", f"resident-{n:03d}") for n in range(150)]
    outside = demo.enroll("south", "visitor")
    print("Running 150 synthetic resident journeys with 12 concurrent clients and a second-site control.", flush=True)

    def exercise(account: Account) -> tuple[str, str]:
        with demo.desk(account) as desk:
            goal = "Personal goal " + account.handle
            desk.post("/api/learning-plan/items", json={"title": goal}).raise_for_status()
            plan = desk.get("/api/learning-plan").raise_for_status().json()
            require([item["title"] for item in plan["items"] if item["origin"] == "resident"] == [goal],
                    "Personal plan isolation failed")
            require(len(plan["items"]) == 4, "Program objectives missing")
            flag = desk.post("/api/flags", json={
                "text": "Recall before feedback", "topic": "Private " + account.handle,
            }).raise_for_status().json()
            require(desk.get("/api/flags").raise_for_status().json() == [flag], "Flag isolation failed")
            path = "/api/flags/" + flag["id"]
            expected = "South" if account == outside else "North"
            pending = assistant_builds(desk, path, expected)
            bundle = desk.get(path + "/bundle").raise_for_status().json()
            require(bundle["status"] == "ready" and "Not reviewed by faculty" in bundle["label"]
                    and [line["source"] for line in bundle["explanation"]] == [expected + " teaching seminar", None],
                    "Unexpected bundle")
            require(desk.get("/api/knowledge/search?q=recall").status_code == 404, "Resident library access")
            receipt = desk.post(path + "/clear", json={}).raise_for_status().json()
            require(receipt["cleared"], "Clearing was lost")
            records = desk.get("/api/arxive").raise_for_status().json()["entries"]
            require(len(records) == 1 and records[0]["title"] == flag["topic"], "ArXive isolation failed")
            require(desk.get("/api/director/sources").status_code == 403, "Unexpected director access")
            require(desk.get("/api/director/proposals").status_code == 403, "Unexpected director access")
            return flag["id"], pending["turn"]

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(exercise, peers))
    flag_ids, tokens = zip(*results)
    require(len(set(flag_ids)) == len(peers) and len(set(tokens)) == len(peers), "Flags and turns must be private")
    control = exercise(outside)
    require(control[1] not in tokens, "The second site received the first site's turn")
    with demo.desk(director) as desk:
        offered = desk.get("/api/director/proposals").raise_for_status().json()
        require([item["body"] for item in offered["waiting"]] == [NOTE] and not offered["added"],
                "150 identical notes must reach the director once, and nothing else")
        require(set(offered["waiting"][0]) == {"id", "kind", "body", "status", "created_on", "beside", "unsure"},
                "A proposal carried more than its text, source and date")
    with demo.desk(peers[0]) as first:
        require(first.get("/api/flags/" + flag_ids[1]).status_code == 404, "Another resident's flag was accessible")
        require(first.get("/api/flags/" + control[0]).status_code == 404, "Cross-site flag was accessible")
        with closing(connect(demo.root / COMMON_DATABASE_FILENAME)) as common:
            membership.set_status(common, site_id="north", status="suspended")
            require(first.get("/api/flags").status_code == 403, "Suspended site still active")
            membership.set_status(common, site_id="north", status="active")
            require(first.get("/api/flags").status_code == 200, "Reactivation failed")
    print("Passed 150 bundle journeys, separate-site control, one shared note, access denials and suspension recovery.")
    rehearse_library(demo, director, peers[:12])


def rehearse_library(demo: Demo, director: Account, readers: list[Account]) -> None:
    """Exercise full, partial and missing coverage while several residents start builds at once.

    Times are observations for this host. Only correctness determines pass/fail.
    """
    print("Activating 10,000 synthetic passages and checking 50 known locations.", flush=True)
    with demo.desk(director) as desk:
        for number in range(100):
            draft = desk.post("/api/director/sources", json={
                "title": f"Workshop {number:03}", "source_kind": "note", "license": "institution_owned",
                "attribution": "Synthetic training example", "rights_confirmed": True,
                "chunks": [{
                    "locator": f"Exercise {k}",
                    "body": f"Exercise series{number:03} skill{k:03}. Check the comparison, write down one "
                            "observation and record the steps before looking at feedback.",
                } for k in range(100)],
            }).raise_for_status().json()
            desk.patch("/api/director/sources/" + draft["id"], json={
                "revision": draft["revision"], "status": "active",
            }).raise_for_status()
        examples = [{
            "question": f"series{j:03} skill{j:03} feedback",
            "expected": {"title": f"Workshop {j:03}", "version": 1, "locator": f"Exercise {j}"},
        } for j in range(50)]
        results = desk.post("/api/director/reference-check", json={"examples": examples}).raise_for_status().json()["results"]
        require(len(results) == 50 and all(r["passed"] and r["rank"] == 1 for r in results),
                "An expected reference was missing or outranked")

    start = threading.Barrier(len(readers), timeout=60)

    def load_questions(account: Account) -> list[float]:
        expected = {}
        with demo.desk(account) as desk:
            for j in range(20):
                phrase = f"series{j:03} skill{j:03} feedback"
                question = (phrase, phrase + " unanswered", phrase + " series099", f"unlisted{j}")[j % 4]
                flag = desk.post("/api/flags", json={"text": question}).raise_for_status().json()
                # Twelve words, as an assistant sends them. The first text answers the first word that has one.
                words = [question, *(f"series{k:03} skill{k:03}" for k in range(j + 1, j + 12))]
                expected[flag["id"]] = words, f"Workshop {j if j % 4 < 3 else j + 1:03}"
            start.wait()
            timings = []

            def timed(request) -> dict:
                before = time.monotonic()
                reply = request().raise_for_status().json()
                timings.append(time.monotonic() - before)
                return reply

            page = timed(lambda: desk.get("/api/pilot/gaps?page=0"))
            require({item["flag"]["id"]: item["bundle"] for item in page["items"]} == dict.fromkeys(expected, "none")
                    and not page["more"], "Unexpected gap list")
            for flag_id, (words, title) in expected.items():
                found = timed(lambda: desk.post(f"/api/flags/{flag_id}/bundle/start", json={"words": words}))  # noqa: B023
                require(found["sources"][0]["title"] == title, "A gap reached the wrong source")
            return timings

    with ThreadPoolExecutor(max_workers=len(readers)) as pool:
        timings = [seconds for each in pool.map(load_questions, readers) for seconds in each]
    print(f"Passed 50 reference checks and {len(readers) * 20} build requests from {len(readers)} residents at once. "
          f"Local request time in seconds, median {median(timings):.2f}, maximum {max(timings):.2f}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rehearse", action="store_true")
    args = parser.parse_args()
    if not args.rehearse:
        if not (DIST / "index.html").is_file():
            parser.error("Build the web app first or run ./scripts/dev.sh --pilot")
        if not sys.stdout.isatty():
            parser.error("Run in an interactive terminal to see temporary sign-in details.")
    with hosted() as demo:
        if args.rehearse:
            rehearse(demo)
        else:
            users = populate(demo)
            print(f"Open {demo.url} in separate browser profiles for each role.")
            print("Temporary training data only. Do not enter real information. Press Ctrl-C to remove the demo.")
            for user in users:
                print(f"Handle {user.handle}    Passphrase {user.passphrase}")
            try:
                threading.Event().wait()
            except KeyboardInterrupt:
                pass
    print("Demo closed and temporary workspaces removed.")


if __name__ == "__main__":
    main()
