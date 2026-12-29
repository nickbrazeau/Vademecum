"""The HTML this server renders: one frame, one set of credential forms.

Two pages use it -- the OAuth consent page and the desk's sign-in -- and they
have to look and behave the same, because they are the same act: a learner
proving who they are before something is done in their name. No script, no
external asset, no cookie set by the page itself.
"""

from __future__ import annotations

import html
import re

from starlette.responses import HTMLResponse, Response

from vademecum.config import web_address

from .store import HANDLE_RULE


def _csp(form_action: str, *, script: bool = False) -> str:
    # A script only where a passkey is asked for (ADR 0036), and only from this address.
    scripts = "script-src 'self'; connect-src 'self'; " if script else ""
    return (
        f"default-src 'none'; {scripts}style-src 'unsafe-inline'; form-action {form_action}; "
        "base-uri 'none'; frame-ancestors 'none'"
    )


# Where a form on a page may end up. Browsers apply `form-action` to the
# redirect that follows a submission as well as to the submission itself, so
# the consent page -- whose approval is a redirect back to the client -- must
# name the places a registered client may redirect to: HTTPS anywhere, or HTTP
# on this machine, exactly the rule `register_client` enforces. The desk's
# sign-in only ever redirects to itself.
FORM_ACTION_SELF = "'self'"
FORM_ACTION_CLIENTS = "'self' https: http://127.0.0.1:* http://localhost:*"

SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "Content-Security-Policy": _csp(FORM_ACTION_SELF),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    # `same-origin`, not `no-referrer`: Chrome serialises the Origin header of
    # a form submission as `null` under `no-referrer`, and the gateway's
    # same-origin check then refuses the learner's own sign-in. With
    # `same-origin` nothing is sent to another site (the consent redirect
    # included) and a same-site submission carries its real origin.
    "Referrer-Policy": "same-origin",
}
CONSENT_HEADERS = {**SECURITY_HEADERS, "Content-Security-Policy": _csp(FORM_ACTION_CLIENTS)}
# The pages that offer a passkey: the sign-in, the passkeys page and the consent page.
PASSKEY_HEADERS = {**SECURITY_HEADERS, "Content-Security-Policy": _csp(FORM_ACTION_SELF, script=True)}
CONSENT_PASSKEY_HEADERS = {**SECURITY_HEADERS, "Content-Security-Policy": _csp(FORM_ACTION_CLIENTS, script=True)}
PASSKEY_SCRIPT = "/auth/passkey.js"
KEPT_PATH = "/what-is-kept"
ENDED = "Your sign-in ended. Your records are kept."
DELETED = (
    "Your records are deleted. Your sign-in, your access dates and the date of the deletion are still here. "
    "Backup copies can hold the records for a few weeks more."
)


def passkey_button(label: str, *, options: str, verify: str = "", form: str = "") -> str:
    """A button the page script turns into a passkey ceremony; hidden where there is none."""
    target = f'data-verify="{html.escape(verify)}"' if verify else f'data-form="{html.escape(form)}"'
    return (
        f'<div class="actions"><button type="button" data-passkey="sign_in" data-options="{html.escape(options)}" {target}>'
        f"{html.escape(label)}</button></div>"
        '<p class="error" id="passkey-status" role="alert"></p>'
        f'<script src="{PASSKEY_SCRIPT}" defer></script>'
    )

BOUNDARY = (
    "Vademecum is educational; nothing it shows is a substitute for clinical judgment, "
    "current guidance or a specialist. Never enter patient identifiers anywhere in it."
)


def hidden(name: str, value: str) -> str:
    return f'<input type="hidden" name="{html.escape(name)}" value="{html.escape(value)}">'


# --- the hosted pilot: what is kept, and whom to ask ---------------------------------------


def contact_link(contact: str) -> str:
    """An email address, a phone number or an https address as a link. Anything else stays plain words."""
    contact = contact.strip()
    if re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", contact, re.ASCII):
        address = f"mailto:{contact}"
    elif re.fullmatch(r"\+?[\d ().-]{7,20}", contact, re.ASCII):
        address = "tel:" + re.sub(r"[^\d+]", "", contact)
    else:
        address = web_address(contact)
    return f'<a href="{html.escape(address)}">{html.escape(contact)}</a>' if address else html.escape(contact)


def terms_link(terms: str) -> str:
    """The program's own terms, if they stand at an https address. Otherwise nothing."""
    address = web_address(terms)
    return f'<p><a href="{html.escape(address)}" target="_blank">Terms</a></p>' if address else ""


def about(contact: str, terms: str) -> str:
    """The foot of the sign-in and consent pages. What nobody has set is not shown.

    Its links open beside the page, so that an invite code already typed is still there.
    """
    ask = f"<p>Questions? Ask {contact_link(contact)}</p>" if contact.strip() else ""
    return (
        f'<footer><p><a href="{KEPT_PATH}" target="_blank">What is kept here, and who can open it</a></p>'
        f"{terms_link(terms)}{ask}</footer>"
    )


def what_is_kept(contact: str, terms: str, practice: bool = False) -> Response:
    """The one text about records, for anyone to read before signing in. It states facts and is nobody's approval.

    What it says about copies is what deploy/vm/backup.py and scripts/host.py do. The month is that of the machine's
    log (deploy/vm/provision.sh) and of an assistant's sign-in, which is renewed about every hour of use. Practice
    questions are named only where the program has turned them on (ADR 0052).
    """
    answers = ", answers to practice questions" if practice else ""
    unseen = " They cannot read your answers to practice questions." if practice else ""
    return page(f"""
<h1>What is kept here, and who can open it</h1>
<h2>What Vademecum keeps</h2>
<p>Your handle, your access dates and the assistants you connected. Also when you joined, when you last signed in, and
when you connected each assistant or chose a new passphrase. Your passphrase is kept only in a scrambled form that nobody
can read.</p>
<p>What you write or build here, with the dates: questions, goals, exam scores, report lines, learning notes, study
bundles{answers} and your settings.</p>
<p>For about a month the server also keeps when you signed in, when your assistants used it, and a log of requests that
holds neither your handle nor your words.</p>
<h2>Who can open it</h2>
<p>You, and the assistants you connect.{unseen}</p>
<p>No page shows any of it to your program director. If your assistant finds a library text out of date, your director
sees a note about that text, without your name, question or notes. That note stays after you delete your records.</p>
<p>The person who runs this server, who may be your director, sees your handle, dates and last sign-in, and could open
the stored files.</p>
<h2>What your assistant gets</h2>
<p>Flagging a question requests a study bundle. Your connected assistant can start it in that chat or pick it up
when you open Vademecum there. It reads your question, learning notes, topics or first words of earlier questions
and passages from your program's library.</p>
<p>Whatever it reads here becomes part of your conversation with it, under the terms of your own account with the company
that makes it. Deleting something here does not delete it there. On its own, Vademecum sends that company nothing.</p>
<h2>Copies</h2>
<p>The records are copied every night, in case something breaks. What you delete is gone from the desk at once, but it
stays in older copies. On the server these are removed after about two weeks.</p>
<p>The person who runs the server can also keep encrypted copies outside it, on another computer or a separate disk. Each
stays there for at least two weeks, and until newer ones are there. A backup of that computer can hold them longer.</p>
<p>If a copy has to be put back, something you deleted after it was made can return. You can delete it again.</p>
<p>If someone's records are damaged, the last good copy of them is kept until that is settled, however old it is. What
you deleted after it was made stays in it just as long.</p>
<h2>What never belongs here</h2>
<p>Names or other details of patients. Vademecum is for general learning, not for the care of a patient.</p>
<h2>Leaving</h2>
<p>You can download or delete your records on the desk, also after your access has ended, but not while it is paused.
When you delete them, the server notes only the date and time.</p>
<p>To have your sign-in removed, ask {contact_link(contact) or "the person who invited you"}. About a month after that,
only a random number is left here, with your access dates and the time of the removal.</p>
{terms_link(terms)}
<p><a href="/">Open Vademecum</a></p>
""", raw=True, title="What is kept")


def learner_forms(
    action_path: str, hidden_fields: str, *, approve_label: str, register_label: str, deny: bool,
    typed: dict[str, str] | None = None, error: str = "", pilot: bool = False,
) -> str:
    """Sign in, or register with an invite. Multi tenancy.

    After a refusal the reason stands beside the form it is about, and what was typed is still
    there. A passphrase never is.
    """
    typed = typed or {}
    joining = typed.get("action") == "register"

    def kept(name: str) -> str:
        return f' value="{html.escape(typed[name][:200])}"' if typed.get(name) else ""

    decline = (
        '<button type="submit" name="action" value="deny" class="secondary" formnovalidate>Decline</button>'
        if deny
        else ""
    )
    first = (
        f'<p>Before you register, it is worth reading <a href="{KEPT_PATH}" target="_blank">what is kept here</a>.</p>'
        if pilot
        else ""
    )
    return f"""
<form method="post" action="{action_path}" autocomplete="off">
  {hidden_fields}
  <h2>Sign in</h2>
  {"" if joining else notice(error)}
  <p class="muted">A sign-in ends by itself after a while. Nothing is deleted when it does.</p>
  <label for="handle">Handle</label>
  <input id="handle" name="handle" type="text" autocomplete="username" autocapitalize="none" spellcheck="false"{kept("handle")}>
  <label for="passphrase">Passphrase</label>
  <input id="passphrase" name="passphrase" type="password" autocomplete="current-password"{" autofocus" if error and not joining else ""}>
  <div class="actions">
    <button type="submit" name="action" value="approve">{html.escape(approve_label)}</button>
    {decline}
  </div>
</form>
<form method="post" action="{action_path}" autocomplete="off">
  {hidden_fields}
  <h2>First time here?</h2>
  {notice(error) if joining else ""}
  <p class="muted">You need an invite code from the person who runs this Vademecum. They can also give you one if
  you lost your passphrase. Type the handle you already have with it.</p>
  {first}
  <label for="invite">Invite code</label>
  <input id="invite" name="invite" type="text" autocapitalize="none" spellcheck="false"{kept("invite")}{" autofocus" if error and joining else ""}>
  <label for="new_handle">Choose a handle</label>
  <input id="new_handle" name="new_handle" type="text" autocomplete="username" autocapitalize="none" spellcheck="false"
   aria-describedby="handle-rule"{kept("new_handle")}>
  <p class="muted" id="handle-rule">{HANDLE_RULE} It is a name for signing in. Nobody else on the desk sees it.</p>
  <label for="new_passphrase">Choose a passphrase (at least 12 characters)</label>
  <input id="new_passphrase" name="new_passphrase" type="password" autocomplete="new-password">
  <label for="new_passphrase_again">The same passphrase again</label>
  <input id="new_passphrase_again" name="new_passphrase_again" type="password" autocomplete="new-password">
  <div class="actions">
    <button type="submit" name="action" value="register">{html.escape(register_label)}</button>
  </div>
</form>
"""


def owner_form(action_path: str, hidden_fields: str) -> str:
    """The owner's passphrase. Single tenancy."""
    return f"""
<form method="post" action="{action_path}" autocomplete="off">
  {hidden_fields}
  <label for="passphrase">Vademecum passphrase</label>
  <input id="passphrase" name="passphrase" type="password" required autofocus
         autocomplete="current-password" minlength="1">
  <div class="actions">
    <button type="submit" name="action" value="approve">Approve</button>
    <button type="submit" name="action" value="deny" class="secondary" formnovalidate>Decline</button>
  </div>
</form>
"""


def notice(error: str) -> str:
    return f'<p class="error" role="alert">{html.escape(error)}</p>' if error else ""


# The desk's own mark (apps/web/src/components/Mark.tsx) in the colors of this page.
MARK = """<svg width="28" height="28" viewBox="0 0 512 512" aria-hidden="true" focusable="false">
<rect width="512" height="512" rx="112" fill="var(--accent)"/>
<path d="M72 300 C138 274 206 282 256 314 L256 438 C206 406 138 398 72 424 Z" fill="var(--bg)"/>
<path d="M440 300 C374 274 306 282 256 314 L256 438 C306 406 374 398 440 424 Z" fill="var(--bg)"/>
<path d="M110 338 C150 326 186 330 220 344 M110 372 C150 360 186 364 220 378 M402 338 C362 326 326 330 292 344 M402 372 C362 360 326 364 292 378" fill="none" stroke="var(--accent)" stroke-opacity="0.4" stroke-width="12" stroke-linecap="round"/>
<path d="M243 206 H269 L264 436 H248 Z" fill="#b8863f"/>
<path d="M222 184 H290 L280 214 H232 Z" fill="#d9a54d"/>
<path d="M256 60 C298 104 322 136 308 170 C300 188 282 196 256 198 C230 196 212 188 204 170 C190 136 214 104 256 60 Z" fill="#e8873a"/>
<path d="M256 112 C278 136 288 154 281 172 C276 184 267 190 256 190 C245 190 236 184 231 172 C224 154 234 136 256 112 Z" fill="#f6d27a"/>
</svg>"""


def page(content: str, *, status: int = 200, raw: bool = False, headers: dict[str, str] | None = None, title: str = "") -> Response:
    name = "p" if raw else "h1"          # A page of one sentence has no other heading.
    inner = content if raw else f"<p>{html.escape(content)}</p>"
    document = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{html.escape(title) + " · " if title else ""}Vademecum</title>
<style>
/* The colors of the desk (pilot.css), so that signing in does not look like another site. */
:root {{ color-scheme: light dark; --fg: #182f45; --bg: #f7f5f0; --muted: #536271; --accent: #17665f;
  --line: #dcd7cc; --field: #fffefb; --field-line: #767d88; --error: #8a2020; }}
@media (prefers-color-scheme: dark) {{ :root {{ --fg: #e1edf6; --bg: #14161a; --muted: #acbac7;
  --accent: #86d2c2; --line: #2b2f36; --field: #1b1e23; --error: #e08b8b; }} }}
body {{ margin: 0; padding: 24px 16px 48px; background: var(--bg); color: var(--fg);
  font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Helvetica Neue", Helvetica, Arial, sans-serif; }}
main {{ max-width: 34rem; margin: 0 auto; }}
h1 {{ font: 500 1.75rem/1.2 ui-serif, Georgia, serif; letter-spacing: -.02em; margin: 0 0 1rem; }}
.brand {{ display: flex; align-items: center; gap: .5rem; margin: 0 0 1.75rem;
  font: 700 1.3rem/1.2 ui-sans-serif, -apple-system, "Helvetica Neue", sans-serif; letter-spacing: -.035em; }}
h2 {{ font-size: 1.1rem; margin: 2rem 0 .25rem; }}
p {{ margin: 0 0 1rem; }}
h1, p {{ overflow-wrap: anywhere; }}
.muted {{ color: var(--muted); }}
a {{ color: var(--accent); }}
footer {{ border-top: 1px solid var(--line); margin-top: 2rem; padding-top: 1rem; }}
form + form {{ border-top: 1px solid var(--line); margin-top: 1.5rem; }}
label {{ display: block; font-weight: 600; margin: 1.25rem 0 .4rem; }}
details {{ margin-top: 1.5rem; }} summary {{ cursor: pointer; color: var(--accent); font-weight: 600; min-height: 44px; }}
ul.plain {{ list-style: none; padding: 0; }} ul.plain li {{ display: flex; gap: .75rem; align-items: center; justify-content: space-between;
  border-bottom: 1px solid var(--line); padding: .5rem 0; }}
input[type=password], input[type=text] {{ width: 100%; box-sizing: border-box; font: inherit;
  padding: .7rem .8rem; border: 1px solid var(--field-line); border-radius: 8px; background: var(--field);
  color: inherit; }}
.actions {{ display: flex; gap: .75rem; margin-top: 1.25rem; flex-wrap: wrap; }}
button {{ font: inherit; font-weight: 600; padding: .75rem 1.1rem; min-height: 44px; border-radius: 8px;
  border: 1px solid var(--accent); background: var(--accent); color: var(--bg); cursor: pointer; }}
button.secondary {{ background: transparent; color: var(--accent); }}
.error {{ color: var(--error); font-weight: 600; }}
:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
</style>
</head>
<body><main><{name} class="brand">{MARK}Vademecum</{name}>
{inner}</main></body>
</html>"""
    return HTMLResponse(document, status_code=status, headers={**SECURITY_HEADERS, **(headers or {})})
