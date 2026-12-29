# Vademecum

*Vade mecum* means “go with me”. Residents bring their own learning questions. For each one
their assistant reads the program's library, looks up current guidance and builds a study bundle.

Vademecum is a study service for the residents of a training program, planned for about 150
residents at several sites. It is a learning tool and not clinical decision support. Details of
patients do not belong in it.

## How it works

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

## What is not done

Everything above is built and tested with invented residents. No real resident uses it yet.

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

## The personal edition of October 2026

Before the hosted service, Vademecum was a workspace for one person on their own Mac. That edition
is still in this repository and still runs, but it [is being retired](docs/retirement.md). The
[project website](https://nicholasbrazeau.com/Vademecum/) and the
[tutorials](docs/tutorials/01-install.md) describe it and not the hosted service.

`./scripts/install.sh` installs it. It needs macOS 14 or later and Python 3.12 or later. Its model
is the owner's own Codex or Claude app, and it holds no API key. Its records stay in
`~/Library/Application Support/Vademecum`, apart from those of the hosted service. The
[technical overview](docs/technical-overview.md#the-personal-mac-workspace) has the other commands.

## License

[MIT](LICENSE).
