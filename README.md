# Vademecum

*Vade mecum* means “go with me”. You can study on your own Mac or take part in a training program.
Both workflows are supported in this checkout.

| Choose | Where to start | What you work with |
| --- | --- | --- |
| **Personal** | Run `./scripts/dev.sh --personal` and open the local address it prints, normally <http://127.0.0.1:5173>. | Your own source files, notebooks, encyclopedia, questions, flashcards and podcasts. [Personal setup](#personal-study-on-a-mac) |
| **Program** | Sign in at the address your program provides. To try both roles with temporary data, run `./scripts/dev.sh --pilot`. | Residents flag gaps and study their own bundles. Directors manage the program's teaching library. [Program setup](#use-it-for-a-program) |

The server determines which desk you see. Your personal records and program records stay separate.
Joining a program leaves your personal workspace in place. See [ADR 0055](docs/adr/0055-personal-and-program-workspaces.md).

The program service is planned for about 150 residents at several sites.
Vademecum is a learning tool and not clinical decision support. Details of
patients do not belong in it.

## Personal study on a Mac

Use `./scripts/install.sh` to set up the original Mac app and connect your assistant.
For a checkout, use `./scripts/dev.sh --personal` with Python 3.12 or newer, Node and npm.
It opens your configured personal records and keeps them between sessions. No program invitation is required.
The default records folder is `~/Library/Application Support/Vademecum`.

1. Add your study materials in **Foundation** or put them in the confidence folders under
   `~/Documents/Vademecum/piles`. Confidence describes how you rate the material.
2. Preview the excerpts and agree to a build. Browse the cited pages in **Encyclopedia**,
   practise board questions and flashcards in **Tutor**, or listen in **Podcast**.
3. Keep your own notebooks in **Notes** and review your gaps on the **Improvement Map**.
   **Settings → Tabs** lets you choose which sections appear and in what order.

Your assistant works through its own account. Material returned by tools becomes part of your
conversation. The [Mac tutorials](docs/tutorials/01-install.md) and
[technical overview](docs/technical-overview.md#the-personal-mac-workspace) cover setup and storage.

## How a program works

1. A resident flags a question. Saving it requests a study bundle.
2. The resident's own assistant, Claude or ChatGPT, reads up to 20 passages from the program's
   library and then looks up current guidance on the web.
3. The assistant builds a study bundle: an explanation, flashcards and a podcast. The server reads
   the podcast aloud.
4. The server checks every library quote word for word and marks every other line as the
   assistant's own. Before the resident can open the bundle, the assistant has to read it again
   and correct it.
5. The resident clears the question when it is answered. Nothing is graded.

Ask your connected assistant to **flag a gap in Vademecum** and include the question.
The assistant starts the bundle in the same conversation. Approve any prompts from your chat.

If you save on the **browser desk**, open Vademecum in your connected assistant to pick up
the next waiting request. In chats that support it, turn on **Settings → Build browser flags here**
in the chat's desk and leave it open to pick up new questions as you save them. A browser
cannot wake a closed assistant. If a build stops, open the question in **Tutor** and use
**Copy study request** in the browser. Paste it in your connected chat to continue.
See [how a flag starts its bundle](docs/adr/0053-a-flag-requests-a-study-bundle.md).

A director looks after the library of one program. When an assistant finds a library text out of
date, the director gets a note without the resident's name or question. No page shows a director
what residents ask or score. Whoever runs the server could still open its files. Residents cannot
browse the library. They can download or delete their own records themselves.

Vademecum has no language model and holds no key to one. What an assistant reads here becomes part
of the resident's conversation with it.

## What remains before a program rollout

The program workflow has been tested with invented residents. No real resident uses it yet.

- No institution has approved the hosting, the privacy terms or the way people sign in. There is
  no Duke sign-in. People get in with an invitation code and a passphrase.
- Nobody has tried the sign-in with the real Claude and ChatGPT apps.
- The commands that run the server serve one site. A second site needs more work first.
- No faculty member has read a bundle. In a
  [trial of two assistants](docs/adr/0048-library-first-then-look-up.md#trial-of-26-december-2026)
  some finished bundles still had a serious error.
- Nobody knows yet whether residents learn more with it.
- Practice questions and the weekly list of shared topics are built and switched off. The program
  has to decide about each.

The [rollout guide](docs/hosted-pilot.md) says what has to be settled first, and how to go from 5
residents to 25 and then 150.

## Try it on invented data

You need Python 3.12 or newer, Node and npm. In the folder of this checkout, run

```sh
./scripts/dev.sh --pilot
```

The terminal shows an address and two sign-ins, one for a resident and one for a director. Use a
separate browser profile for each. A sample bundle is ready to read. Ctrl-C ends the session and
removes its data. The [checklist](docs/local-evaluation.md) goes through both roles step by step.

`./scripts/dev.sh --rehearse` sends 150 invented residents through the same service without a
browser.

The hosted service checks for missing workspaces, sign-ins and library storage. An established
database that disappears cannot silently reopen empty while its presence mark remains. The
[recovery guide](docs/hosting.md#someones-records-are-damaged) explains how to protect earlier copies.

## Use it for a program

| To | Start with | Guide |
| --- | --- | --- |
| Prepare the library on your Mac | `./scripts/dev.sh --library` | [Director library](docs/director-library.md) |
| Prepare an offline release for a managed Linux VM | `python -m scripts.managed --help` | [Linux handoff](docs/managed-linux.md) |
| Test the service privately in a Mac virtual machine | `./scripts/host.sh` | [Test hosting](docs/hosting.md) |
| Let people in, a few at a time | the open decisions | [Rollout](docs/hosted-pilot.md) |
| Answer an IT or privacy reviewer | who can reach what, and what is kept | [Technical overview](docs/technical-overview.md) |

## Where things are

| Path | What it holds |
| --- | --- |
| `apps/api` | The server that keeps the records and the library and checks what assistants send |
| `apps/mcp` | The gateway: sign-in, the pages of the desk and the tools for assistants |
| `apps/web` | The desks of residents and directors |
| `deploy/managed`, `scripts/managed.py` | Offline packaging and restricted Linux deployment |
| `deploy/vm`, `scripts/host.sh` | Shared service files, backups and the Mac test machine |
| `docs/terms-draft.md` | A draft of the terms for residents, for the program to decide on |
| `docs/adr` | Every design decision with its reasons |
| `AGENTS.md` | The product's rules, for anyone (or any coding assistant) who changes it |
| `deploy/cloudflare`, `docs/tutorials`, `docs/design`, `schemas`, `site` | Parts of the personal edition |

[GitHub](.github/workflows/ci.yml) runs the server and web tests and the rehearsal for every push.
The browser tests need Chrome and run
[on your own computer](docs/hosted-pilot.md#reproducible-preflight).

## Why this exists

Vademecum started while I was studying for my medicine boards.

On the wards I was constantly wanting to look something up, and there was rarely time to do
it properly. A question would come up on rounds, I would open a tab on my phone, then another,
and by the end of the week there were dozens of them. They sat there until they were skimmed
or closed. Whatever I meant to learn from them mostly went with them.

At the same time I noticed when I really had room to learn in residency. It wasn't long study
blocks. It was the drive home, a gap between admissions, ten minutes before sign-out. Those
minutes were real, but nothing I had was built for them. A textbook needs a desk. A question
bank needs a session. A tab I opened on Tuesday has no idea what I got wrong on Monday.

The hosted service is made for those minutes. A question on rounds is written down once and not
lost in a tab. Its bundle can be read, or heard as a podcast, when there is time. The resident
decides when the question is answered and can look back at it later.

## License

[MIT](LICENSE).
