# 0049. Connecting Claude and ChatGPT

Built on 26 December 2026. It was tested with stand-ins that send what the two apps are documented to send. **The real apps have not been tried.** They need a public address, and opening one is the director's step.

## Why

The resident's own assistant is the only model Vademecum has ([ADR 0045](0045-gap-bundles-built-from-sources.md)). If it cannot connect, or loses its connection every week, no bundle is built. The sign-in was written for one person and the assistant on their own Mac. Held against the published rules of Claude and ChatGPT, it had faults that only the real apps would have shown, and one resident could have kept another from signing in.

## Decision

1. **The address is all a resident needs.** They add one address, ending in `/mcp`, to their assistant. The assistant finds the sign-in by itself, registers, and opens Vademecum's own page in the browser. The resident signs in there with handle and passphrase and approves. The assistant never sees the passphrase. A slash at the end of the address does no harm.
2. **An approval goes back to the assistants' own sites only.** These are claude.ai, claude.com and chatgpt.com, or a program on the resident's own computer. Everything else is refused before anyone is asked to sign in. The list is one setting, `VADEMECUM_MCP_ASSISTANT_HOSTS`.
3. **A connection lasts while it is used.** The assistant's pass is good for one hour, and the assistant renews it by itself. A connection that was not used for 30 days ends. Someone who comes back after that may think their records are gone, so the desk and the sign-in page say that they are kept. If the answer to a renewal is lost on the way, the assistant may ask again with the same token for one minute. Later than that, a used token counts as stolen and the whole connection ends.
4. **Everyone looks after their own sign-in.** The page **Your sign-in** lists the assistants a person has let in, with the site and the last use, and disconnects any of them. The person can also change the passphrase there and sign out of every browser. The gateway answers all of this itself, because the API has no part in sign-ins. A new passphrase ends every assistant and every other browser, because someone who knew the old one may have connected them. Signing out of every browser leaves the assistants connected. Someone who has not been let in yet, or whose access is paused, has the page as well. It shows nothing of the program.
5. **Guessing locks out the guesser, not the owner.** A handle is no secret. Five wrong passphrases in 15 minutes lock a handle for the network they came from. Fifty lock it everywhere. One network gets 40 wrong attempts in all, because a whole hospital may share one address. Only a wrong passphrase or a wrong invitation counts. A handle that is already taken does not. A form that another website sends does not count either, because only Vademecum's own page holds what such a form must bring along. What was typed as a handle is kept only as a digest, because it can be a passphrase in the wrong field.
6. **A lost page is not lost work.** After a refusal the reason stands beside the form it is about, and what was typed is still there, except the passphrase. A tab that was left open goes on after its owner signs in again, and never sends one person's draft under another person's name.
7. **Titles in plain words.** Each tool has a title a resident understands, such as "Read the library for a gap". A tool that only hands out text is marked as reading, so that an app may use it without asking each time. Whatever saves something is marked as writing.
8. **The service says whether it can work.** The public health address answers "ok" only if the records service answers within five seconds, and asks it at most once in ten. It says nothing else about the copy.
9. **Each request stands alone.** The server keeps no session with an assistant, so an open chat goes on after a restart or a release. It offers no stream to listen on either, because it never sends anything by itself.

## What this does not do

- There is no second factor. Whoever knows a handle and its passphrase is that person.
- There is no Duke sign-in. It needs the institution.
- Vademecum cannot see which model or which plan an assistant uses, or whether it asks its owner before it uses a tool. That is decided by the app and its settings.
- What an assistant has read here stays in its conversation when the connection ends.
- One network shares 40 wrong attempts. Someone who uses them up on purpose keeps everyone behind the same address from signing in for up to 15 minutes. Open desks and connected assistants go on.
- Anyone can ask to register an assistant. A flood of such requests cannot fill the disk or end a connection, but it can hold up new ones while it lasts.

## Not done

- One evening with the real Claude and ChatGPT apps, on the web and on a phone, with an invented resident: connect, build and check a bundle, listen to the podcast, end the connection. Count how often each app asks for permission.
