"""The OAuth consent page: approve a connection from an assistant.

A client's ``/authorize`` request lands here by redirect with an unguessable,
single-use request id. The page names the client and where it will be sent
back to, says plainly what a connection can do, and asks for a credential:

* **single tenancy** -- the owner's passphrase, set once on the Mac;
* **multi tenancy** -- a learner's handle and passphrase, or, the first time,
  an invite code with a handle and passphrase of their choosing. The learner
  the page signs in is carried on the authorization code and, from there, on
  every token, which is how the API knows whose workspace to open (ADR 0010).

Approving mints an authorization code and redirects; declining redirects with
``access_denied``. No cookie, no session, no script, no external asset.

What never appears in a log: a passphrase, an invite code, the request id,
the code. A handle is logged nowhere either; a sign-in is an event name.
"""

from __future__ import annotations

import hmac
import html
import logging
import secrets
from collections.abc import Callable
from urllib.parse import urlsplit

from anyio import CapacityLimiter, to_thread
from mcp.server import MCPServer
from mcp.server.auth.provider import construct_redirect_uri
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from ..config import CONSENT_PATH
from . import pages
from .passphrase import MIN_LENGTH, TOO_SHORT
from .store import (
    HANDLE,
    HANDLE_ATTEMPTS,
    INVALID_INVITE,
    WRONG_HANDLE,
    AccessStore,
    InviteError,
    network_of,
    plain_name,
    subject_of,
)

logger = logging.getLogger("vademecum_mcp.consent")

NO_PASSPHRASE = (
    "No passphrase has been set on Source yet, so nothing can be approved. On "
    "Source, run: ./scripts/mcp.sh passphrase"
)
EXPIRED = (
    "This sign-in request has expired or was already used. Start again from the "
    "assistant."
)
WRONG = "That passphrase is not right."
WRONG_LEARNER = "That handle and passphrase do not match."
WRONG_CURRENT = "Your current passphrase is not right."
MISMATCH = "The two passphrases did not match."
RENEWED = "This page was renewed. Please sign in once more."


def locked(remaining: int) -> str:
    return f"Too many wrong attempts. Try again in {(remaining + 59) // 60} minute(s)."


def register_learner(store: AccessStore, form: dict[str, str]) -> str | InviteError:
    """Redeem an invite from a submitted form. The learner id, or the refusal."""
    first = form.get("new_passphrase", "")
    if first != form.get("new_passphrase_again", ""):
        return InviteError(MISMATCH)
    try:
        return store.redeem_invite(
            code=form.get("invite", ""), handle=form.get("new_handle", ""), passphrase=first
        )
    except InviteError as exc:
        return exc


# Checking a passphrase is slow on purpose. On a thread, and two at a time, it holds up nobody else.
HASHING = CapacityLimiter(2)


async def identify(
    store: AccessStore, request: Request, form: dict[str, str], then: Callable[[str], str] = str,
) -> tuple[str | None, str, int]:
    """Sign a learner in, or register one with an invite. What `then` opens for their id, or what to say and its status."""
    registering = form.get("action") == "register"
    handle = "" if registering else form.get("handle", "").strip().lower()[:64]
    address = request.client.host if request.client else ""
    async with HASHING:                             # The lock as well, or guesses sent all at once would pass it together.
        remaining, subject = store.address_lockout(address, handle), ""
        if not remaining and HANDLE.match(handle):
            subject = await to_thread.run_sync(subject_of, handle)
            remaining = store.lockout_remaining(subject, attempts=HANDLE_ATTEMPTS)
        if remaining:
            logger.warning("sign_in_locked_out")
            return None, locked(remaining), 429
        if registering:
            outcome = await to_thread.run_sync(register_learner, store, form)
            if not isinstance(outcome, InviteError):
                logger.info("learner_registered")
                return then(outcome), "", 200
            refusal = outcome.message
        else:
            found = await to_thread.run_sync(
                lambda: store.authenticate(handle=handle, passphrase=form.get("passphrase", ""), subject=subject, then=then))
            if found is not None:
                return found, "", 200
            refusal = WRONG_LEARNER
        if refusal in {WRONG_LEARNER, INVALID_INVITE, WRONG_HANDLE}:  # A guess at a secret. A whole hospital's typing mistakes are none.
            store.record_address_failure(address, handle)
    logger.info("registration_refused" if registering else "sign_in_refused")
    return None, refusal, 200


def replace_passphrase(store: AccessStore, handle: str, form: dict[str, str]) -> str | InviteError:
    """What a code for a lost passphrase does, with a code that is made and used at once.

    So every session ends, an older code for this person ends as well, and nobody who was shut out
    in the meantime is let back in.
    """
    try:
        return register_learner(store, {**form, "invite": store.create_invite(handle=handle), "new_handle": handle})
    except InviteError as exc:
        return exc


async def change_passphrase(store: AccessStore, request: Request, learner_id: str, form: dict[str, str]) -> tuple[str, int]:
    """Someone signed in chooses a new passphrase. What to say when it is refused, and the status."""
    new = form.get("new_passphrase", "")
    if new != form.get("new_passphrase_again", ""):
        return MISMATCH, 422                        # A typing mistake. No secret was tried yet.
    if len(new) < MIN_LENGTH:
        return TOO_SHORT, 422                       # Before a code is made, which would end the one an operator gave.
    handle = next((one.handle for one in store.list_learners() if one.id == learner_id), "")
    known, refusal, status = await identify(store, request, {"handle": handle, "passphrase": form.get("passphrase", "")})
    if known is None:
        return (WRONG_CURRENT, 422) if refusal == WRONG_LEARNER else (refusal, status)
    async with HASHING:
        outcome = await to_thread.run_sync(replace_passphrase, store, handle, form)
    if isinstance(outcome, InviteError):
        return WRONG_CURRENT, 422                   # Another change came first. This person never saw the code that ended.
    logger.info("passphrase_changed")
    return "", 204


def register(
    mcp: MCPServer, store: AccessStore, *, tenancy: str = "single", public_url: str = "", pilot: bool = False,
    about: str = "", practice: bool = False,
) -> None:
    multi = tenancy == "multi"
    from ..desk import same_origin
    from . import passkeys

    party = passkeys.Party.of(public_url) if public_url else None
    origin, key = public_url.rstrip("/").lower(), secrets.token_bytes(32)

    def stamp(request: Request, request_id: str) -> str:
        """What the page holds for the network that asked for it. Another website can send its form, but cannot read it."""
        network = network_of(request.client.host if request.client else "")
        return hmac.new(key, f"{request_id} {network}".encode(), "sha256").hexdigest()

    @mcp.custom_route(CONSENT_PATH, methods=["GET", "POST"], include_in_schema=False)
    async def consent(request: Request) -> Response:
        if request.method != "POST":
            request_id = request.query_params.get("request", "")
            pending = store.get_pending(request_id)
            if pending is None:
                return pages.page(EXPIRED, status=400)
            return _form(store, request_id, pending.client_id, pending.params.redirect_uri, stamp=stamp(request, request_id),
                         multi=multi, passkey=party is not None, pilot=pilot, about=about, practice=practice)

        raw = await request.form()
        form = {key: str(value) for key, value in raw.items() if isinstance(value, str)}
        request_id = form.get("request", "")
        action = form.get("action", "approve")
        pending = store.get_pending(request_id)
        if pending is None:
            return pages.page(EXPIRED, status=400)
        params = pending.params

        def again(error: str, *, status: int = 200) -> Response:
            return _form(store, request_id, pending.client_id, params.redirect_uri, stamp=stamp(request, request_id),
                         multi=multi, error=error, status=status, passkey=party is not None, pilot=pilot, about=about,
                         practice=practice, typed=form)

        if action == "deny":
            store.consume_pending(request_id)
            logger.info("consent_denied")
            return _redirect(
                construct_redirect_uri(str(params.redirect_uri), error="access_denied", state=params.state)
            )

        def approve(learner_id: str | None) -> str:
            """The code for the assistant, or nothing when this request was answered in the meantime."""
            consumed = store.consume_pending(request_id)
            return store.create_code(consumed.client_id, consumed.params, learner_id=learner_id) if consumed else ""

        if not multi and action == "passkey" and party is not None:
            # Approved with Face ID (ADR 0036): the same lockout as the passphrase.
            remaining = store.lockout_remaining()
            if remaining:
                logger.warning("consent_locked_out")
                return again(locked(remaining), status=429)
            import json as _json

            try:
                credential = _json.loads(form.get("credential", "") or "{}")
            except ValueError:
                credential = {}
            if passkeys.sign_in(store, party, form.get("challenge_id", ""), credential if isinstance(credential, dict) else {}) is None:
                logger.info("consent_refused")
                return again("That passkey was not accepted.")
        elif not multi:
            if not store.has_passphrase():
                return pages.page(NO_PASSPHRASE, status=403)
            remaining = store.lockout_remaining()
            if remaining:
                logger.warning("consent_locked_out")
                return again(locked(remaining), status=429)
            if not store.verify_passphrase(form.get("passphrase", "")):
                logger.info("consent_refused")
                return again(WRONG)
        else:
            # Counted as an attempt, it would let any website lock a whole hospital out. A tab that a chat keeps in a
            # sandbox looks the same from here, but it holds the stamp.
            if not same_origin(request, origin) and not hmac.compare_digest(
                    form.get("stamp", "").encode(), stamp(request, request_id).encode()):
                logger.info("consent_cross_origin_refused")
                return again(RENEWED, status=403)
            code, refusal, status = await identify(store, request, form, approve)
            if code is None:
                return again(refusal, status=status)

        if not multi:
            code = approve(None)
        if not code:
            return pages.page(EXPIRED, status=400)
        logger.info("consent_approved")
        return _redirect(
            construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)
        )


def _redirect(url: str) -> Response:
    return RedirectResponse(url=url, status_code=302, headers=pages.CONSENT_HEADERS)


def _form(
    store: AccessStore,
    request_id: str,
    client_id: str,
    redirect_uri: object,
    *,
    stamp: str,
    multi: bool,
    error: str = "",
    status: int = 200,
    passkey: bool = False,
    pilot: bool = False,
    about: str = "",
    practice: bool = False,
    typed: dict[str, str] | None = None,
) -> Response:
    client = store.get_client(client_id)
    name = html.escape(plain_name(client.client_name if client else ""))
    where = html.escape(urlsplit(str(redirect_uri)).netloc or "its own site")
    hidden_fields = pages.hidden("request", request_id)
    headers = pages.CONSENT_HEADERS
    if multi:
        credentials = pages.learner_forms(
            CONSENT_PATH,
            hidden_fields + pages.hidden("stamp", stamp),
            approve_label="Sign in and approve",
            register_label="Register and approve" if pilot else "Create my workspace and approve",
            deny=True,
            typed=typed,
            error=error,
            pilot=pilot,
        )
        error = ""                               # Said beside the form it is about.
    else:
        credentials = pages.owner_form(CONSENT_PATH, hidden_fields)
        if passkey and store.passkeys():
            # Face ID first; the passphrase underneath, for an in-app browser without passkeys.
            credentials = (
                f'<form method="post" action="{CONSENT_PATH}" id="consent-passkey">{hidden_fields}'
                '<input type="hidden" name="action" value="passkey"><input type="hidden" name="challenge_id">'
                '<input type="hidden" name="credential"></form>'
                + pages.passkey_button("Approve with Face ID", options="/login/passkey/options", form="consent-passkey")
                + f"<details><summary>Use passphrase instead</summary>{credentials}</details>"
            )
            headers = pages.CONSENT_PASSKEY_HEADERS
    reach = (
        "A connected assistant can read your flags, study bundles, learning plan, learning history, learning notes, exam "
        "scores and the lines you entered from exam reports, and library texts for your gaps. It can add, change and clear "
        f"flags, build study bundles{' and practice questions' if practice else ''}, change your plan and your learning notes, and "
        "add exam scores. For a director it can read and decide notes on outdated library texts."
        if pilot else
        "A connected assistant can read your study material and learning points, record knowledge-gap "
        "flags, and start builds and grading on your behalf."
    )
    body = f"""
<h1>Connect {name} to Vademecum?</h1>
<p>You are approving a connection from <strong>{name}</strong>. Afterwards it is sent back to
<strong>{where}</strong>.</p>
<p>{reach} Anything it reads becomes part of that
assistant's conversation with its provider. {pages.BOUNDARY}</p>
{pages.notice(error)}
{credentials}
{about}
"""
    return pages.page(body, status=status, raw=True, headers=headers, title="Connect an assistant")
