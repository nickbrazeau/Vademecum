"""Disposable hosted pilot on two loopback ports. Never opens a configured data directory."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import logging
import re
import secrets
import signal
import socket
import sys
import threading
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import httpx
import uvicorn
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.db import COMMON_DATABASE_FILENAME, connect
from vademecum.logging_setup import configure_logging
from vademecum.storage import membership
from vademecum.storage.common import wire
from vademecum_mcp.api_client import ApiClient
from vademecum_mcp.auth.store import AccessStore
from vademecum_mcp.config import McpSettings
from vademecum_mcp.server import build_http_app

LOCAL = "127.0.0.1"
ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "apps/web/dist"
APP = "https://chatgpt.com/connector/oauth/rehearsal"  # Where an assistant's sign-in ends. Only compared. Nothing here opens it.
SEEN = 40_000  # An assistant that works from a script sees no more bytes of one result.


@dataclass(frozen=True)
class Account:
    handle: str
    passphrase: str = field(repr=False)
    session: dict[str, str] = field(default_factory=dict, repr=False, compare=False)  # What the browser sends once it is signed in.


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
    def desk(self, account: Account, *, again: bool = False):
        """A browser that signs in, or `again` the one that did so before."""
        with httpx.Client(base_url=self.url, headers={"Origin": self.url}, timeout=60, trust_env=False) as browser:
            if not again:
                reply = browser.post("/login", data={"handle": account.handle, "passphrase": account.passphrase})
                require(reply.status_code == 303, "an invented person can sign in")
                profile = browser.get("/api/pilot/access").raise_for_status()
                account.session.update({"Cookie": reply.headers["set-cookie"].partition(";")[0],
                                        "X-Vademecum-View": profile.headers["x-vademecum-view"]})
            browser.headers.update(account.session)
            yield browser


class Assistant:
    """What the ChatGPT and Claude apps do for one resident, from the first sign-in on. No model runs here."""

    def __init__(self, web: httpx.Client, address: str, account: Account) -> None:
        self.web, self.address, self.account = web, address, account
        self.gaps: list[str] = []  # Those that it flagged.
        self.largest = 0           # Bytes of its longest result so far.

    def connect(self) -> None:
        """Find the sign-in through the refusal and register, which is done once. Then sign in."""
        refused = self.web.post(self.address, json={})
        require(refused.status_code == 401, "an assistant without a sign-in is refused")
        about = self.web.get(re.search(r'resource_metadata="([^"]+)"', refused.headers["www-authenticate"])[1]).raise_for_status().json()
        self.resource = about["resource"]
        self.server = self.web.get(
            about["authorization_servers"][0].rstrip("/") + "/.well-known/oauth-authorization-server").raise_for_status().json()
        self.client_id = self.web.post(self.server["registration_endpoint"], json={
            "client_name": "ChatGPT", "redirect_uris": [APP], "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
        }).raise_for_status().json()["client_id"]
        self.sign_in()

    def sign_in(self) -> None:
        """The resident approves it in the browser, and the app exchanges the code for its tokens and renews them."""
        secret = secrets.token_urlsafe(48)
        code = self.approval(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()).decode().rstrip("="))
        self.tokens = self.fetch(grant_type="authorization_code", code=code, redirect_uri=APP, code_verifier=secret,
                                 resource=self.resource).raise_for_status().json()
        self.renew()

    def approval(self, challenge: str) -> str:
        """The part that takes place in the resident's browser. It ends at the app's own address, with the code."""
        state = secrets.token_urlsafe(16)
        with httpx.Client(timeout=60, trust_env=False) as browser:
            form = browser.get(self.server["authorization_endpoint"], follow_redirects=True, params={
                "client_id": self.client_id, "redirect_uri": APP, "response_type": "code", "scope": "vademecum offline_access",
                "code_challenge": challenge, "code_challenge_method": "S256", "state": state, "resource": self.resource})
            require(form.status_code == 200, "a registered app finds the page where the resident approves it")
            sent = browser.post(form.url.copy_with(query=None), data={
                "request": form.url.params["request"], "handle": self.account.handle, "passphrase": self.account.passphrase})
        address = sent.headers.get("location", "")
        back = parse_qs(urlsplit(address).query)
        require(address.startswith(APP) and back["state"] == [state], "an approval goes back to the app that asked")
        return back["code"][0]

    def fetch(self, **form: str) -> httpx.Response:
        return self.web.post(self.server["token_endpoint"], data={"client_id": self.client_id, **form})

    def renew(self) -> None:
        """As every hour. The first reply is lost, so the app asks once more in the same way."""
        old = self.tokens["refresh_token"]
        for _ in range(2):
            reply = self.fetch(grant_type="refresh_token", refresh_token=old)
            require(reply.status_code == 200, "an assistant can renew its sign-in")
        self.tokens = reply.json()

    def ask(self, method: str, **params) -> httpx.Response:
        return self.web.post(self.address, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, headers={
            "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18",
            "Authorization": f"Bearer {self.tokens['access_token']}"})

    def shut_out(self) -> bool:
        return (self.ask("tools/list").status_code == 401
                and self.fetch(grant_type="refresh_token", refresh_token=self.tokens["refresh_token"]).status_code in (400, 401))

    def use(self, tool: str, **arguments) -> tuple[bool, str]:
        """Whether the tool did it, and what it said."""
        reply = self.ask("tools/call", name=tool, arguments=arguments)
        require(reply.status_code != 401, "an assistant is still signed in")
        text = reply.raise_for_status().text
        result = json.loads(text[text.index("{"):])["result"]  # As it is, or as the one event of a stream.
        said = result["content"][0]["text"]
        self.largest = max(self.largest, len(said.encode()) + wire(result.get("structuredContent")))  # Some go out twice.
        require(self.largest < SEEN, "no result of a tool is longer than an assistant sees")
        return not result.get("isError"), said

    def call(self, tool: str, **arguments) -> dict:
        done, said = self.use(tool, **arguments)
        require(done, f"{tool} does what it is asked")
        return json.loads(said)

    def twice(self, tool: str, **arguments) -> dict:
        """The first reply is lost, so the app sends the same again."""
        first = self.call(tool, **arguments)
        require(self.call(tool, **arguments) == first, f"{tool} answers again when only its reply was lost")
        return first

    # The four steps of a bundle.

    def read(self, gap: str, words: list[str]) -> dict:
        found = self.call("build_gap_bundle", flag_id=gap, words=words)["data"]
        require(found["sources"] and all(set(source) == {"handle", "title", "text"} for source in found["sources"]),
                "a build gets of each text only its title and words")
        return found

    def write(self, gap: str, bundle: dict) -> None:
        sent = self.twice("submit_gap_bundle", flag_id=gap, **bundle)
        require(sent["status"] == "needs_check" and self.call("get_gap_bundle", flag_id=gap) == {"status": "needs_check"},
                "no bundle is shown before its second check")

    def check(self, gap: str, lines: list[str]) -> str:
        """Read every line and return the turn for the answer. A long check comes in parts, each with the place of the next."""
        part = self.call("check_gap_bundle", flag_id=gap)["data"]
        names = [line["line"] for line in part["lines"]]
        while "turn" not in part:
            part = self.call("check_gap_bundle", flag_id=gap, after=re.search(r"after='([^']+)'", part["read"])[1])["data"]
            names += [line["line"] for line in part["lines"]]
        require(names == lines, "a check has every line that was not read since it changed, and no other")
        return part["turn"]

    def answer(self, gap: str, turn: str) -> None:
        done = self.twice("submit_gap_bundle_check", flag_id=gap, turn=turn, corrections=[], missing=[])
        bundle = self.call("get_gap_bundle", flag_id=gap)
        require(done == {"status": "ready"} and bundle["status"] == "ready" and "Not reviewed by faculty" in bundle["label"],
                "a bundle is ready once its check changes nothing, and says that no faculty reviewed it")


class Unmet(RuntimeError):
    """What should have happened, in words that name no person and no record."""


def require(condition: bool, expected: str) -> None:
    if not condition:
        raise Unmet(expected)


@contextmanager
def serve(app, sock):
    """Only a duplicate of the listener is closed at the end, so that the next start is found at the same address."""
    server = uvicorn.Server(uvicorn.Config(
        app, host=LOCAL, port=sock.getsockname()[1], access_log=False, log_level="error",
        proxy_headers=False, timeout_graceful_shutdown=10,
    ))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock.dup()]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 30
        while not server.started:
            require(thread.is_alive() and time.monotonic() < deadline, "both services start")
            thread.join(0.05)
        yield
    finally:
        server.should_exit = True
        thread.join(15)
        require(not thread.is_alive(), "both services stop")


@contextmanager
def hosted():
    """Shut down the gateway and API before removing synthetic data."""
    with TemporaryDirectory(prefix="vademecum-demo-") as temporary, local_servers(Path(temporary), synthetic=True) as demo:
        yield demo


@contextmanager
def local_servers(root: Path, *, synthetic: bool = False):
    """Loopback pair shared by the disposable demo and the director's local library."""
    with listeners() as pair, services(root, pair, synthetic=synthetic) as demo:
        yield demo


@contextmanager
def listeners():
    """Two free loopback ports. They stay taken while the services stop and start again."""
    with socket.socket() as internal, socket.socket() as web:
        internal.bind((LOCAL, 0))
        web.bind((LOCAL, 0))
        yield internal, web


@contextmanager
def services(root: Path, pair: tuple[socket.socket, socket.socket], *, synthetic: bool = False):
    configure_logging(logging.WARNING)  # As the hosted services do, so that no error is written out with its message.
    internal, web = pair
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
        title = site.title() + " teaching seminar"
        publish(desk, title, [
            {"locator": "Page 1", "body": QUOTE + " Write your answer first, then compare it with the example."},
            {"locator": "Page 2", "body": "Write a prediction before looking at the result."},
        ])
        objectives = desk.get("/api/director/objectives").raise_for_status().json()
        require({item["status"] for item in objectives} == {"all_terms", "partial", "none"},
                "objectives have full, partial and no coverage")
        checks = desk.post("/api/director/reference-check", json={"examples": [
            {"question": "Recall before feedback", "expected": {"title": title, "version": 1, "locator": "Page 1"}},
            {"question": "Prediction journal", "expected": {"title": title, "version": 1, "locator": "Page 2"}},
            {"question": "Comparison group", "expected": None},
        ]}).raise_for_status().json()
        require(all(item["passed"] for item in checks["results"]), "each faculty reference check finds its page")
    return director


def publish(desk: httpx.Client, title: str, chunks: list[dict]) -> None:
    """A director's two steps for a text: save it, then release it."""
    staged = desk.post("/api/director/sources", json={
        "title": title, "source_kind": "note", "license": "institution_owned", "rights_confirmed": True,
        "attribution": "Original synthetic teaching example · training use only", "chunks": chunks,
    }).raise_for_status().json()
    desk.patch("/api/director/sources/" + staged["id"], json={
        "revision": staged["revision"], "status": "active",
    }).raise_for_status()


QUOTE = "Try recall before reading feedback."
CORRECTION = {"line": "C3", "why": "The answer is too short to learn from.", "back": "Recall first, then compare"}
NEW_STATEMENT = "Spacing the next attempt a day later strengthens recall."
NOTE = "Compare your answer with two examples, not with one."
WORDS = ["recall", "recall before feedback", "retrieval practice", "feedback", "self testing"]
QUESTION = {
    "stem": "A resident practices with an invented case of a patient with chest pain. She has read the case and put it away. "
            "A page with feedback lies beside her.",
    "lead_in": "What should she do before she turns that page?",
    "answer": {"text": "Write down her answer from memory", "why": "An answer from memory comes before the feedback."},
    "others": [
        {"text": "Read the feedback twice", "why": "Reading comes after her own answer, not before it."},
        {"text": "Ask a colleague for the answer", "why": "That is feedback, too, and she has not tried to recall anything yet."},
        {"text": "Copy the case into her notes", "why": "Copying is not recalling."},
        {"text": "Go on to the next case", "why": "Then she never compares her answer with the example."},
    ],
    "rests_on": [1],
}


def written(pending: dict, turns: int = 16) -> dict:
    """The bundle an assistant writes from what a build hands out. No model runs here. A long podcast takes more `turns`."""
    handle = next(s["handle"] for s in pending["sources"] if QUOTE in s["text"])
    return {
        "turn": pending["turn"],
        "explanation": [
            {"text": "Answer from memory before you read the feedback.", "basis": "source", "handle": handle, "quote": QUOTE},
            {"text": NEW_STATEMENT, "basis": "new"},
        ],
        "flashcards": [{"front": f"Sample prompt {n}", "back": "Recall first", "rests_on": [1]} for n in (1, 2, 3)],
        "podcast_script": [
            {"speaker": speaker, "text": text, "rests_on": [1]} for _ in range(turns) for speaker, text in (
                ("A", "Close the handout and say what you remember before you read the feedback. Then compare "
                      "your answer with the example and note the one thing you left out."),
                ("B", "So the order matters. I try to recall it first, and only then do I look at the feedback."),
            )
        ],
        "pronunciations": [{"word": "recall", "sounds_like": "ree KAWL"}],
    }


def longest(pending: dict, turns: int) -> dict:
    """As many statements and cards as a bundle can have. Its check comes in parts, and an assistant reads it without its script."""
    bundle, long = written(pending, turns), " ".join([NEW_STATEMENT] * 12)
    bundle["explanation"] += [{"text": long, "basis": "new"}] * 14
    bundle["flashcards"] += [{"front": f"Sample prompt {n}", "back": long, "rests_on": [3]} for n in range(4, 13)]
    return bundle


def assistant_builds(desk: httpx.Client, path: str, site: str) -> dict:
    """The requests a resident's assistant makes for one flag."""
    pending = desk.post(path + "/bundle/start", json={"words": WORDS}).raise_for_status().json()
    sources = pending["sources"]
    require(pending["status"] == "ready_to_build" and sources
            and all(set(s) == {"handle", "title", "text"} and s["title"].startswith(site) for s in sources),
            "a build gets the texts of its own site, and of each only its title and words")
    bundle = written(pending)
    built = desk.post(path + "/bundle", json=bundle).raise_for_status().json()
    require(built["status"] == "needs_check" and desk.get(path + "/bundle").json() == {"status": "needs_check"},
            "no bundle is shown before its second check")
    check = desk.post(path + "/bundle/check/start", json={}).raise_for_status().json()
    again = desk.post(path + "/bundle/check", json={
        "turn": check["turn"], "corrections": [CORRECTION], "missing": []}).raise_for_status().json()
    require(again["status"] == "needs_check" and desk.get(path + "/bundle").json() == {"status": "needs_check"},
            "a corrected line is not shown before it was read again")
    check = desk.post(path + "/bundle/check/start", json={}).raise_for_status().json()
    require([line["line"] for line in check["lines"]] == ["S1", "C3"], "the second look has only the lines that changed")
    desk.post(path + "/bundle/check", json={
        "turn": check["turn"], "corrections": [], "missing": [],
        "outdated": [{"handle": bundle["explanation"][0]["handle"], "note": NOTE}]}).raise_for_status()
    return pending


def assistant_asks(desk: httpx.Client, path: str) -> None:
    """The requests an assistant makes for one practice question: write it, solve it without its answer, read it again."""
    def step() -> dict:
        return desk.post(path + "/start", json={}).raise_for_status().json()

    desk.post(path, json={"turn": step()["turn"], "questions": [QUESTION]}).raise_for_status()
    solve = step()
    letter = next(one["letter"] for one in solve["questions"][0]["choices"] if one["text"] == QUESTION["answer"]["text"])
    solved = {"turn": solve["turn"], "answers": [{"question": "Q1", "letter": letter}], "withdraw": []}
    desk.post(path + "/check", json=solved).raise_for_status()
    done = desk.post(path + "/check", json={"turn": step()["turn"], "answers": [], "withdraw": []}).raise_for_status().json()
    require(done["status"] == "ready" and done["questions"] == 1, "a sample question passes both steps of its check")


def populate(demo: Demo) -> tuple[Account, Account]:
    director = seed(demo)
    resident = demo.enroll("north", "resident")
    with demo.desk(resident) as desk:
        desk.post("/api/learning-plan/items", json={"title": "Prepare for journal club"}).raise_for_status()
        for text, topic in (("Comparison group", "Trial design"), ("Prediction journal", "Study habits"),
                            ("Recall before feedback", "Learning methods")):
            flag = desk.post("/api/flags", json={"text": text, "topic": topic}).raise_for_status().json()
        # One sample bundle, so both desks have something to read without an assistant connected.
        path = "/api/flags/" + flag["id"]
        assistant_builds(desk, path, "North")
        if "questions" in desk.get(path + "/bundle").json():  # Only with VADEMECUM_QUESTIONS_ENABLED=true (ADR 0052).
            assistant_asks(desk, path + "/bundle/questions")
    return resident, director


def stop(*_) -> None:
    """Ctrl-C ends the rehearsal. When it is ending already, another one would only cut off the clean-up."""
    if sys.exception() is None:
        print("Stopping. This can take up to a minute.", file=sys.stderr, flush=True)
        raise KeyboardInterrupt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rehearse", action="store_true")
    if parser.parse_args().rehearse:
        sys.path.insert(0, str(ROOT))  # Started as a file, this folder alone is on the path.
        from scripts.pilot_rehearsal import rehearse
        signal.signal(signal.SIGINT, stop)
        try:
            return rehearse()
        except KeyboardInterrupt:
            raise SystemExit("Stopped. The temporary folder is removed.") from None
    if not (DIST / "index.html").is_file():
        parser.error("Build the web app first or run ./scripts/dev.sh --pilot")
    if not sys.stdout.isatty():
        parser.error("Run in an interactive terminal to see temporary sign-in details.")
    with hosted() as demo:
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
