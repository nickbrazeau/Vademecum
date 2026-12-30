# Technical overview of the hosted service

This page is for an IT or privacy reviewer who has never seen Vademecum. It describes the hosted service as the code in
this repository builds it: its parts, who can reach what, what is stored, what leaves it and what is not protected.

It is a description and not an approval. The [rollout gates](hosted-pilot.md#proposed-rollout-gates) list what has to be
settled before residents use the service. The [hosting guide](hosting.md) has the operator's commands, the
[director library](director-library.md) the rules for library texts, and the [decision records](adr/) the reasons.

## 1. What it is for

Vademecum helps medical residents study. A resident writes down a question, which the desk calls a gap or a flag. The
resident's own AI assistant, Claude or ChatGPT, reads texts from the program's library, looks up current guidance on the
web and writes a short lesson on that question. The lesson is called a study bundle. It has an explanation, flashcards and
a podcast. Vademecum keeps the library, the questions and the bundles, and it checks what the assistant sends back.

There are three roles:

- A resident keeps their own questions, goals and bundles.
- A director looks after the library of one residency program. The code calls a program a site.
- The operator runs the server and lets people in. This can be a director.

The service is for general learning questions and not for the care of a patient. Nobody may enter details of a patient.
The sign-in pages and the fields on the desk say so, but nothing detects such details if someone enters them anyway. No
Business Associate Agreement is offered. Vademecum is an educational product and not a medical device. It does not replace
clinical judgment, the institution's current guidance or a specialist.

## 2. Its parts

The [managed Linux handoff](managed-linux.md) describes the intended server and the checks IT must run there.
The Mac is a test device. The diagram, machine settings, Tailscale integration and Mac backup commands below
describe that test environment. The Linux package leaves ingress, account provisioning, system policy, alerting
and off-machine backup storage to the institution. The same application, tenant and library boundaries apply.

```text
  a person's browser          Claude or ChatGPT, after this person connected it
          +------------- https --------------+
                           v
        Tailscale's relay: passes the encrypted traffic on
                           |
====== the operator's Mac: no open port, no shared folder ===================
 +------------ virtual machine: Debian 13, run by Lima ---------------------+
 |                         v                                                |
 |  Tailscale's program          https ends here                            |
 |                         v     http, inside the machine only              |
 |  gateway, 127.0.0.1:8766      sign-in, the pages of the desk, assistants |
 |                         v     http, inside the machine only              |
 |  API, 127.0.0.1:8765          records, library, checks                   |
 |                         v                                                |
 |  podcast reader               one recording at a time                    |
 |                                                                          |
 |  /var/lib/vademecum           databases, recordings, sign-ins            |
 |  /var/backups/vademecum       nightly copies                             |
 +--------------------------------------------------------------------------+
                           v     by command, or weekly while the watch is on
        encrypted copies on the Mac, and on a second disk if one was named
```

| Part | What it does |
| --- | --- |
| Virtual machine | Runs everything below. It is made with [Lima](https://lima-vm.io) and Apple's own virtualization, with 4 processors, 4 GB of memory and a disk of up to 20 GB |
| [Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel) | Gives the service its public web address. A relay at Tailscale passes the encrypted traffic to a program inside the machine, and HTTPS ends there |
| Gateway | Signs people in, delivers the pages of the desk and answers assistants. It passes each request on to the API with that person's session |
| API | Opens the databases, decides who may do what, searches the library and checks what assistants send |
| Podcast reader | Reads the script of a finished podcast aloud with two computer voices. The API starts it for one recording at a time |
| Desk | The web pages for residents and directors. An assistant can also show the resident's desk inside a conversation |

There is no language model in the machine, and Vademecum calls none. The only model is the assistant of the resident or
the director. It runs at its maker and asks Vademecum for what it needs. The computer voices are a speech model that runs
in the machine. The same code can run on [another server](hosted-pilot.md#run-an-isolated-staging-instance). The rest of
this page describes the virtual machine.

## 3. Who can reach what

| From | To | Allowed |
| --- | --- | --- |
| The internet | The gateway, through Tailscale | Yes, while the public address is switched on |
| The internet, or the network the Mac is on | Anything else in the machine | No |
| The operator's account on the Mac | Everything in the machine, as its administrator | Yes, through the machine's console and a key made for it |
| The machine | The Mac's files, programs and open ports | No. It gets its network address and the answers to name lookups from the Mac |
| The machine | Other devices on the Mac's network | No |
| Gateway and API | Any network | No. A try is refused and logged |
| Gateway | The databases of residents, their recordings, the library and the nightly copies | Not the files. It asks the API with the session of the person who is signed in |
| Tailscale's program | Records, copies and settings | No |
| Debian and Tailscale's program | The internet | Yes, for updates, the clock and Tailscale's own traffic |

The gateway and the API run under the same account, `vademecum`, because both need the store of sign-ins. The account has
no login and no administrator rights, and the system it sees is read-only. The API may write to the records folder. The
gateway may write only to the folder with the sign-ins. The rest of the records folder and the folder with the nightly
copies are hidden from it. The rules are in the [firewall file](../deploy/vm/firewall.nft) and in the
[unit files](../deploy/vm/) of the services. A test reads both.

Whoever can use the operator's account on the Mac can open everything in the machine, including the records of every
resident. No page and no command of Vademecum shows the operator what a resident wrote. Nothing technical prevents the
operator from reading the files.

## 4. What is stored, and for how long

| Store | Content | Who can open it | How long it stays |
| --- | --- | --- | --- |
| Shared database, one for all sites | For each site its library with rights and credits, its learning goals, notes about outdated texts, and what faculty found when they read a text, with the reader's name. Also who has access: a random account number, role, status and last day | The API. A director sees the library, goals, notes and readings of their own site in the browser | Until someone changes it. Older versions of a library text are kept until a director removes the text for good. Then a random number, the date and a hash of its words stay. A director can also remove a reader's name |
| One database for each resident | Questions, study bundles, learning notes, goals, learning history, lines from exam reports and exam scores. Practice questions and what the resident answered, where these are switched on | The API, for this resident's own sessions | Until the resident deletes it or the operator removes the person |
| Recordings | The podcast of a finished bundle, as an MP3 file | The API. It is played only in the resident's browser | Until the question is cleared, changed or deleted, or a newer bundle has passed its check |
| Sign-in store | Handle, hash of the passphrase, times of registration, of each new passphrase and of the last sign-in, times of sign-ins and renewals for up to about a month, connected assistants, each with its name, return address and time of registration, digests of sessions, invitation codes and the handles tried last | The gateway and the API. A command shows the operator each handle with its dates | Until the operator removes the person. An assistant that someone else approved as well stays registered, and so do the newest 200 that nobody approved. Sessions and codes end as listed in [section 6](#6-assistants) |
| Marks of deletions | For each deletion a random account number, the time, and whether the person or only the records went | The API | They are not removed |
| Nightly copies in the machine | Every database. No recordings | The API and the jobs that make and test them | 14 days, and always the newest 3 |
| Sealed copies on the Mac, and in a second place if the operator named one | The same, encrypted | Whoever has both the file and the key | At least 14 days, and until 3 newer ones exist, or 1 newer one in the second place. Old ones go when a new one arrives in the same place |
| Logs | Described in [section 10](#10-logs) | The operator | At most 30 days and 200 MB |

Residents find a short form of this table on the page `/what-is-kept` of the service. Anyone can read it without signing
in. Vademecum asks a resident for no name, no email address and no employee number. A handle is whatever the person chose
to type, so it can still tell who they are. The network address someone signs in from is not written down.

Each resident has a separate database file, and one request can open only the file of the person who made it. Sites are
not separated in this way. The library of every site is in the one shared database, and each query is limited to the site
of the person who asks.

A question that is deleted is removed from the database, and its words are overwritten in the file. Copies made before
that still hold it. With one sealed copy a week they are gone after 22 days. A second disk that is not plugged in keeps
them longer, and so can a backup of the whole Mac, for example with Time Machine. Time Machine leaves out the disk of the
machine. While someone's records are damaged, the last copies that hold them in good order stay everywhere until that is
settled, whatever their age.

A resident can add one broad topic from a fixed list to a weekly overview for their site. This is off unless the operator
switches it on. It names no one and leaves out small groups. It is kept in memory and never written to a file
([ADR 0043](adr/0043-director-library-and-review-topics.md)).

## 5. People

Getting in takes two steps. First the operator sends an invitation code. With it the person chooses a handle, which is a
name for signing in, and a passphrase of at least 12 characters. This opens nothing yet. Then the operator lets that
handle in, with a site, a role and, for a resident, a last day. Vademecum does not know whose handle it is. The operator
has to make sure of that first.

The API looks up the site, the role, the status and the last day on every request and not only at sign-in. An account
keeps one site and one role. When the operator suspends someone, every session of that person ends and their next request
is refused.

The passphrase is not stored. The sign-in store keeps a hash of it, made with scrypt (N 16384, r 8, p 1) and a random
salt. Someone who has lost the passphrase gets a new code from the operator and chooses another. Someone who knows it can
change it on the desk, where a wrong try counts like one at the sign-in page. Either way every other browser and every
assistant has to sign in again.

After 5 wrong tries a handle is locked for the network they came from. After 50 on one handle, the handle is locked
everywhere. After 40 from one network, nobody there can sign in, and a hospital can be one network. Only tries of the last
15 minutes count, so a lock ends by itself. What someone typed as a handle can be a passphrase in the wrong field. It is
kept only as a digest that is as slow to guess as the hash of a passphrase. There is no second factor, no passkey and no
Duke sign-in yet.

A resident can download their records, as a file for programs or as a page to read, and can delete them. Both are done in
the browser and still work after the last day, but not while the person is suspended. Deleting takes the database and the
recordings away. The handle and the enrollment stay until the operator removes the person. After that only the ended
enrollment and the mark of the deletion are left, both under a random number, and the copies until they are removed. Only
the log of the machine names the handle for up to 30 days, because it holds the operator's command.
[ADR 0050](adr/0050-leaving-and-removal.md) has the details. Nothing is deleted by itself when a last day passes. How long
the records of former residents may stay is not decided yet.

## 6. Assistants

A resident connects Claude or ChatGPT with one web address, which is the public address followed by `/mcp`. MCP is the
open protocol with which an assistant uses the tools of another service. The assistant opens a page of Vademecum, where
the person signs in and approves the connection. The assistant never gets the passphrase. It gets a token, which is a
random key that stands for this person and this assistant. The exchange follows OAuth 2.1 with PKCE.
[ADR 0049](adr/0049-connecting-assistants.md) has the details.

An approval is sent only to `claude.ai`, `claude.com` or `chatgpt.com`, or to a program on the person's own computer.
Vademecum cannot see which model or which plan is behind a connection.

| What | How long it lasts |
| --- | --- |
| Access token of an assistant | 1 hour |
| Refresh token of an assistant, which gets the next access token | 30 days. Each use replaces it with a new one |
| Session in a browser | 7 days |
| Invitation code | 7 days, and one use |
| Lock after wrong tries | 15 minutes |

Residents and directors see their connected assistants on the desk under "Your sign-in" and can disconnect each one. A
connection also ends when the assistant signs out, when nobody uses it for 30 days, when the person changes the
passphrase, is suspended or removed, and when an old refresh token is used again, because it may have been stolen. "Sign
out of every browser" does not end the connections of assistants.

These are all the tools. Every connection sees the whole list, and the API refuses the ones that do not belong to the
person's role. The library and all other work of a director stay in the browser.

| For | Tools | What they do |
| --- | --- | --- |
| Residents | `list_flags`, `flag_knowledge_gap`, `update_flag`, `clear_gap` | Read, save, change and clear questions. Saving starts the bundle when needed |
| Residents | `resume_gap_bundle`, `build_gap_bundle`, `submit_gap_bundle`, `check_gap_bundle`, `submit_gap_bundle_check`, `get_gap_bundle` | Resume, build, check and show a study bundle |
| Residents | `get_learning_profile`, `set_learning_profile` | Read and change the learning notes and the length of podcasts |
| Residents | `get_learning_plan`, `add_learning_plan_item`, `update_learning_plan_item` | Read and change goals |
| Residents | `list_learning_events`, `list_board_scores`, `record_board_score` | Read the learning history, read and add exam scores |
| Residents | `open_vademecum`, `app_request` | Show the desk inside the conversation and carry its requests. The desk there cannot download or delete the records or add a line from an exam report |
| Directors | `review_source_proposals`, `submit_source_proposal_review` | Judge the notes about outdated library texts |

## 7. What leaves the service

| What | To whom | When |
| --- | --- | --- |
| The question and its topic, the meanings of its abbreviations, the resident's learning notes and podcast length, up to 20 of their other questions (the topic, or the first 120 characters if there is none, and whether it is open), and up to 20 sections of library texts with their titles and any corrections that belong to them | The maker of the resident's assistant | The assistant starts or resumes the bundle requested by a flag |
| The lines of the bundle and the library texts they quote | The maker of the resident's assistant | The assistant makes its second check |
| Questions, finished bundles, goals, learning notes, learning history, exam scores and lines from exam reports | The maker of the resident's assistant | The resident asks for them, or opens the desk inside the conversation |
| The statements of a finished bundle, and practice questions with their answers. Never what the resident answered | The maker of the resident's assistant | The resident asks for practice questions, and only while they are switched on |
| Notes about outdated library texts, with the text beside them. No name and no question | The maker of the director's assistant | The director asks for the review |
| Encrypted traffic, and with it which network connects and when | Tailscale | While the public address is on |
| Requests for updates and for the time | The servers of Debian and Tailscale, and time servers | Every day |
| Requests for program packages and for the voice files | The Python and npm package indexes and GitHub | The operator installs a release |
| The public name of the service, as a name lookup | The name server 1.1.1.1 | The operator's command, or the watch every 15 minutes, checks whether the address answers |

What an assistant receives becomes part of the conversation with it, under the terms of that person's own account.
Vademecum cannot delete it there.

The assistant searches the web with its own tools and not through Vademecum. The rules it gets with each build tell it to
search with general medical words only. Vademecum can neither see nor prevent what it does there.

Some things never go to an assistant: a passphrase, anything of another resident, and where a library text comes from. The
assistant gets the text and its title, without its credits, its place in the original or its record number.

Vademecum sends nothing on its own. It reports no statistics and no errors, and its pages load nothing from other sites.
Searches in PubMed and in series of teaching cases belong to the personal product. They are switched off here, and the
firewall would refuse them. By default Tailscale's program would send its own log to Tailscale, with the start and end of
connections between machines. The setup [turns that off](https://tailscale.com/docs/features/logging).

## 8. How a study bundle is made and checked

1. The resident saves a question on the desk or through the assistant. The same transaction records a
   [request for its bundle](adr/0053-a-flag-requests-a-study-bundle.md). A connected assistant can start it
   with the same tool call. Only the resident can clear the question.
2. The assistant names 5 to 20 search words. The API looks them up in the library of the resident's site and does not keep
   them. It sends up to 20 sections of texts that are in use. Texts marked "Local practice" come first and take at most a
   quarter of these places.
3. The assistant reads them, looks up current guidance on the web and sends a bundle.
4. The API checks the bundle. If a check fails, it stores nothing and says what is wrong.
5. The assistant reads the bundle again as a second check and looks things up again. The API puts its corrections in place
   and asks for another look at them. The bundle is finished when a check changes nothing and misses nothing.
6. The podcast reader records the script.

The next time the resident opens the desk in a chat, the assistant can take one waiting browser request.
The resident can also turn on **Build browser flags here** for the life of a desk in a chat that accepts
messages. The desk then checks every 20 seconds. Only the resident's own connection can use the random
ticket that travels with a request. No question or search words go in the message. If the chat closes
or declines, the resident can copy a request in Tutor and continue it in a connected chat.

The API checks these things:

- Every quote from the library is there word for word. It does not cut through a word, a number or a range, and it does
  not leave out a "not" just before it.
- The figures in a statement that quotes a text are in that text. The usual units of doses, volumes, times, lengths and
  laboratory values are compared, too, and so are how often an amount is given and whether it goes by body weight.
- The bundle has no link, no web address and no article number, and none of the usual phrases about the sources.
- The bundle has all its parts within their limits, and the podcast has about the length the resident chose.
- Each step is answered once, within 30 minutes, and only while the question and the texts are still the same. The same
  answer sent again changes nothing.
- At each opening, every library text the bundle was built on is still in use and unchanged. If one was put on hold or
  replaced, or the library accepted another bundle's correction to it, the bundle is no longer shown. A resident who had
  already cleared the question reads that on the desk.

Only the assistant judges these things. It is usually the same one that wrote the bundle:

- whether a statement says what its quote means
- whether a statement that quotes no library text is right and current
- whether an important condition or a danger is missing
- whether every part of the question is answered

Nobody checks these things:

- No faculty member reads a bundle before the resident does.
- The API cannot tell whether the assistant really looked anything up.
- Nothing checks whether a question or a bundle speaks about a patient.

Every finished bundle says that it was built by the assistant, that a machine checked it and that no faculty member
reviewed it. It says how many of its statements quote the library and that Vademecum did not check the rest. On the desk
each of those is marked "From your assistant". In a conversation the mark is longer: "From your assistant. Not checked by
Vademecum."

When an assistant finds a library text out of date, its note goes to the director without the resident's name or question.
The API refuses a note with certain phrases that speak of a person. It cannot find every such note. The director's own
assistant judges the note, and the director decides where it is unsure. What the assistant accepts becomes a library text
that is marked as written by a machine and not reviewed by faculty. Notes about local practice, and about texts that
faculty read and found sound, always wait for the director. A text in which faculty find a serious fault is put on hold at
once, and no bundle built on it is shown any more.

[ADR 0045](adr/0045-gap-bundles-built-from-sources.md) and [ADR 0048](adr/0048-library-first-then-look-up.md) describe the
bundle and its checks, [ADR 0046](adr/0046-a-bundles-podcast-is-read-aloud-on-the-server.md) the recording, and
[ADR 0051](adr/0051-faculty-reading-and-local-practice.md) local practice and what faculty read. Short practice questions
on a finished bundle are switched off ([ADR 0052](adr/0052-practice-questions-on-a-finished-bundle.md)). While they are on,
an assistant has three more tools: `write_gap_questions`, `submit_gap_questions` and `submit_gap_questions_check`. The API
checks the form of a question. It cannot see a wrong answer.

## 9. Encryption

| Where | How it is protected |
| --- | --- |
| Between a browser or an assistant and the machine | HTTPS. It ends in Tailscale's program inside the machine |
| Between the programs inside the machine | Not encrypted. The traffic does not leave the machine |
| Passphrases | Not stored. Only a scrypt hash is kept |
| Sessions and invitation codes | Not stored. Only a SHA-256 digest is kept |
| A connected app's own secret, if it was given one | Stored as it is. It opens nothing without a person's approval |
| Databases, recordings and nightly copies in the machine | Not encrypted by Vademecum. They are on the Mac's disk, which FileVault encrypts |
| Sealed copies on the Mac and in a second place | AES-256-GCM, with one key for all copies |
| The key to the sealed copies | In the Keychain of the operator's Mac |

The machine cannot be made while FileVault is off. FileVault protects a Mac that is switched off or waits for its first
sign-in. It does not protect the files on a Mac that is running with someone signed in.

## 10. Logs

For each request the API writes the time, a random number, the kind of request, the path, the status and how long it took.
The gateway writes events such as "signed in" or "sign-in refused". Of an error both write the type and where in the
program it happened, and not its message, which could quote a question. Only an error while one of them starts or stops
is written in full, for the operator. Nothing that a resident wrote is read at that moment. Neither writes a name, a
handle, a network address, a question, an answer or a search word. The logs of Debian and of Tailscale's program are kept
in the same place, and Vademecum does not decide what is in them.

This protects the residents' privacy and limits what an investigation can find:

- The logs show that a request was made and not by whom.
- Debian writes each command of the operator into its log, and with it the handle the command was about. The handle of
  someone who was removed is gone from it after 30 days.
- A path can hold the random number of a question. Only someone who can also open the databases can tell whose it is.
- The sign-in store keeps the last sign-in of each handle. It also keeps when a person signed in, for about eight days,
  and when their assistants renewed their sign-in, for about a month. The times at which a person registered, connected an
  assistant or chose a new passphrase stay until the operator removes the person.
- The shared database keeps when a library text was changed and not which director changed it.

## 11. Packages and updates

The Python packages are fixed to the versions the tests ran with. The [list](../deploy/vm/requirements.txt) has SHA-256
digests for each package, and an installation accepts no other file. The voice files are checked in the same way, and so
are the packages the desk is built with, against a [list of their own](../apps/web/package-lock.json). Vademecum's own
code comes from the operator's checkout and is not downloaded.

Debian and Tailscale's program update themselves every day. If an update needs a restart, the machine restarts at 04:30.
The Python packages do not update themselves. The operator installs new versions, runs the tests, records the digests and
installs a new release. The status command says so when a release is more than 60 days old.

A release first makes a copy of the records, starts on it and opens every resident's database in it, beside the running
service. If it does not start or cannot open one, it is not put in use. Nothing a resident wrote is shown or logged. The
message says only how many databases there are and how many did not open. If the release then does not start on the records
themselves, the one before it is started again. Changes to the databases go one way only, so an older release may not be
able to open them. The copy is for that case.

## 12. Copies, restoring and moving

Every night at 03:30 the machine copies all databases, checks each copy and packs them. These copies stay in the machine
and are not encrypted. The operator's command `backup` makes a new one, encrypts it and keeps it on the Mac. With `--also`
it puts the same file in a second place, such as a disk that is kept elsewhere. With `--test` it unpacks the newest copy in
the machine, starts the API and the gateway on it and opens every resident's database, and it compares the newest copy on
the Mac with the list inside it. If a second destination is configured it opens that encrypted file as well.
Before the next delivery it checks the previous file against its saved digest.

A resident's database that is damaged or cannot be read is left out, so that everyone else's is still copied. The name of
the copy and every message about it say how many are missing and not whose. The status command and the watch report it. If
nothing is left of someone's records, the copy puts a note in their place. Their desk then does not open, so that they do
not begin an empty one. If the shared database or the store of sign-ins is gone or damaged, no copy is made, and that is
reported as well.

The API keeps one empty file per established workspace outside the workspace, keyed by the same opaque folder name.
At startup it records existing files by their presence alone. A missing or empty database then prevents only that
workspace from opening, even before a backup runs. The backup counts a missing folder as damaged and keeps its last
usable copy. A deliberate deletion removes the presence mark and preserves the separate record of deletion.

The operator can also switch on a watch. It looks at the service every 15 minutes and makes a sealed copy once a week, as
long as the Mac is awake and the operator is signed in to it. The [hosting guide](hosting.md#keep-it-healthy) has the
commands.

A restore first tests the copy in the same way, beside the records. Only then does it put the copy in place of the
present records, which stay in the machine for another 14 days. All sessions end. If someone deleted all their records,
was removed or was suspended after the copy was made, that is applied again, as far as the machine still knows it. If it
cannot know, the desk stays off until the operator has looked. A single question that was deleted since then can return.

To open a sealed copy, someone needs the file under its original name and the key. The key is a random number of 32 bytes,
written as 44 characters. Without it nobody can open a copy, so the operator should keep it in a password manager as well.
The program is not needed. The file begins with the characters `VDMH1` and a nonce of 12 bytes. The rest is encrypted with
AES-256-GCM, with the file name without `.sealed` as additional data. Inside is a compressed tar archive of databases.

A copy can be restored on another Mac after the machine has been made there. It holds no recordings, which are made again
from their scripts, and no settings, which have to be set again. Moving to a different kind of server has not been tried.

## 13. Known limits and open risks

- The service runs on one computer. When this Mac sleeps, loses its network or restarts and nobody signs in to it, nobody
  can use the service. That can suit a few testers and not 150 residents. The operator learns of a stop only from a notice
  of the watch on the same Mac.
- The operator's commands serve one site. A second site needs more work first.
- The workspace checks cannot detect a loss before the first presence mark, a simultaneous loss of both directories
  or every replacement with a different, valid database. Independent recovery copies remain important.
- One person can open everything. No second person has to agree, and nobody else would notice.
- No one from outside has reviewed the security. No institution has approved the service, and Duke's rules for networks,
  sign-in and records have not been applied to it.
- The gateway is the part that strangers can reach. Whoever took it over could read every request and answer that passes
  through it, including passphrases as they are typed. It writes the store of sign-ins that the API trusts, so they could
  also open a session for any account and read its records through the API.
- Strangers can make it hard to get in. Enough wrong tries lock a handle everywhere for 15 minutes, and a flood of
  invented assistants holds up new connections while it lasts. Whoever is already signed in or connected goes on.
- Whoever controls the operator's Tailscale account can point the public address at another computer and collect
  passphrases there.
- What an assistant reads is with its maker afterwards. This includes parts of licensed library texts. The program needs
  the right to use each text in this way.
- Sign-in was built from the published rules of Claude and ChatGPT. It has not been tried with the real apps.
- The load of 150 residents was rehearsed with invented people, twelve of them with a stand-in for an assistant. Nobody
  has seen it in real use.
- Finished bundles can be wrong. In a
  [trial of two assistants](adr/0048-library-first-then-look-up.md#trial-of-26-december-2026) some still had a serious
  error after the second check. No faculty member has read a bundle yet.
- Nothing has been measured about learning. Nobody knows yet whether residents learn more with this service.

## 14. Settings of the hosted service

The settings are in the file `/etc/vademecum/vademecum.env` in the machine. It starts as a copy of
[`vademecum.env`](../deploy/vm/vademecum.env) and holds no secret. A later release does not change it. The commands
`tunnel` and `offline` change the public address in it. The command `setting` changes the contact, the address of the
terms and the switches for residents that are off by default, and nothing else. It accepts only values that the services
can read, and puts the old one back when the desk does not start with the new one. "Default" means that the file does not
set it. A test compares this table with the code.

| Setting | Default | In the machine | Meaning |
| --- | --- | --- | --- |
| `VADEMECUM_DATA_DIR` | not set | `/var/lib/vademecum` | The folder with the records. The hosted service does not start without it |
| `VADEMECUM_VOICES_DIR` | not set | `/opt/vademecum/voices` | The folder with the voice files |
| `VADEMECUM_BACKUP_DIR` | `/var/backups/vademecum` | default | The folder for the nightly copies |
| `VADEMECUM_TENANCY` | `single` | `multi` | One owner, or many people with separate records. The hosted service needs `multi` |
| `VADEMECUM_MODEL_PROVIDER` | `codex` | `host` | Which assistant does the thinking. `host` means the one that the person connected, and the hosted service accepts nothing else |
| `VADEMECUM_PILOT_ENABLED` | `false` | `true` | Runs the hosted service instead of the personal product |
| `VADEMECUM_LITERATURE_ENABLED` | `true` | `false` | Searches in PubMed |
| `VADEMECUM_CASES_ENABLED` | `true` | `false` | Lists of teaching cases from public sites |
| `VADEMECUM_SOURCES_FOLDER_ENABLED` | `true` | `false` | Reads files from a folder on the owner's computer |
| `VADEMECUM_HOST` | `127.0.0.1` | default | The address both services listen on. They refuse any other |
| `VADEMECUM_PORT` | `8765` | default | The port of the API |
| `VADEMECUM_MCP_PORT` | `8766` | default | The port of the gateway |
| `VADEMECUM_MCP_LISTEN_ALL` | `false` | default | Lets the gateway listen on every network. It is meant for a container with a private network and stays off here |
| `VADEMECUM_MCP_PUBLIC_URL` | empty | `http://127.0.0.1:8766` | The one address people and assistants use. It must be HTTPS unless it is on the same computer |
| `VADEMECUM_MCP_DESK_DIST` | not set | `/opt/vademecum/current/desk` | The folder with the pages of the desk |
| `VADEMECUM_MCP_API_TIMEOUT` | `240` | default | Seconds the gateway waits for an answer of the API |
| `VADEMECUM_MCP_ACCESS_TOKEN_TTL` | `3600` | default | Seconds an access token lasts |
| `VADEMECUM_MCP_REFRESH_TOKEN_TTL` | `2592000` | default | Seconds a refresh token lasts |
| `VADEMECUM_MCP_DESK_SESSION_TTL` | `604800` | default | Seconds a session in a browser lasts |
| `VADEMECUM_MCP_ASSISTANT_HOSTS` | `claude.ai,claude.com,chatgpt.com` | default | The sites an approval may be sent to |
| `VADEMECUM_SUPPORT_CONTACT` | empty | default | Whom residents can ask. It is shown on the sign-in pages, on `/what-is-kept` and at the foot of the desk |
| `VADEMECUM_TERMS_URL` | empty | default | The address of the program's own terms, shown in the same places |
| `VADEMECUM_REVIEW_TOPICS_ENABLED` | `false` | default | The weekly list of topics that residents share |
| `VADEMECUM_QUESTIONS_ENABLED` | `false` | default | Short practice questions on a finished bundle |

The file also sets `PYTHONDONTWRITEBYTECODE` and `PYTHONUNBUFFERED`, which belong to Python. The programs know more
settings than these. The others belong to the personal product, and the hosted service does not need them.

## The personal Mac workspace

Vademecum also supports independent study on one person's Mac.
[ADR 0055](adr/0055-personal-and-program-workspaces.md) keeps that workspace separate from a program.
The original [decision records](adr/) 0001 to 0039 describe it. It needs macOS 14 or later,
Python 3.12 or newer, and Node to build its web pages.

| To | Run |
| --- | --- |
| Install it and connect the Codex or Claude app | `./scripts/install.sh`, then open <http://127.0.0.1:8765> |
| Run it from a checkout | `./scripts/dev.sh --personal`, then open the printed address, normally <http://127.0.0.1:5173> |
| Connect an assistant again, or change the folder it reads | `./scripts/mcp.sh setup codex`, `setup claude` or `setup folder` |

Its records are in `~/Library/Application Support/Vademecum`. It reads files from the folders `highconfidence`,
`mediumconfidence` and `lowconfidence` in `~/Documents/Vademecum/piles`. Never use its records folder for the hosted
service. Each product refuses a folder of the other.

After the owner agrees, it sends excerpts of their files to their assistant. It also looks things up in PubMed and on
public podcast and case sites.
