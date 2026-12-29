# 0053. A flag requests a study bundle

28 December 2026. Applies to the hosted resident desk and its connected assistants.

## Why

An assistant could record a gap and stop. Tutor could then ask whether the bundle was
ready indefinitely. A status check cannot start the work. The resident's assistant
chooses the search words, reads the library and looks up guidance under
[ADR 0048](0048-library-first-then-look-up.md). The server has no model or key.

## Decision

Saving an explicit gap requests its bundle. There is still just one required input
from the resident, the question. A report area, an exercise, a visit to Today or a
check in Tutor never creates a flag or starts a build.

* **In conversation**, the assistant gives its own search words with
  `flag_knowledge_gap`. The tool saves the gap and starts the reading in one call.
  Its result includes the first passages and the turn for the submission. The assistant
  continues through the separate check. An older client that supplies only the question
  gets the saved request and instructions to choose words and continue.
* **Inside the chat desk**, a successful save asks the host to continue the conversation.
  The message contains fixed words and a random ticket. It contains no question, search
  words, source text or account details. The host may decline or require confirmation.
* **In a browser**, the request waits for the resident's assistant. Opening Vademecum
  in a connected chat offers the oldest waiting browser request. Where the chat accepts
  messages, **Settings → Build browser flags here** also lets that desk pick up one waiting
  request every 20 seconds while open. The choice ends when the desk closes. A browser
  session cannot start a conversation on its own.

The chat desk uses the [MCP Apps message contract](https://github.com/modelcontextprotocol/ext-apps/blob/main/src/spec.types.ts)
or the host's [follow-up message bridge](https://developers.openai.com/plugins/build/chatgpt-ui).
It never connects directly to a model provider. The question, learning preferences,
earlier topics or first words of questions and library excerpts become part of the
resident's conversation as the assistant uses its tools.

## Recovery

The question and a single request are saved in one transaction in that resident's
database. A ticket stands for one version of one gap. It grants no access. Only the
resident's connected assistant may take or resume it. Two chats cannot both take the
same automatic offer. A chat save is never offered automatically to another chat.

An offer does not count as a start. **Study bundle started** means the server issued a
build turn. Repeating the save can return the same unexpired turn for the same material.
An expired turn can be replaced. If a current draft awaits a check, the assistant
continues there. A changed source requires a new reading. The bundle only appears
after the separate check finishes with no corrections or omissions.

If a reply is lost or the conversation stops, the resident can open the question in
Tutor and choose **Continue in this chat** or **Copy study request**. Pasting the latter
in a connected chat resumes just that question. Earlier unfinished flags get this
option without automatically sending them to a chat.

A changed question, a change of existing topic, clearing or deletion retires the old
request. Filing a question under its first topic keeps it. Reopening a question with
a current finished bundle reuses that bundle. Reopening one whose sources have changed
asks for a replacement. A successful check retires the request and leaves the flag open
until the resident clears it.

## Trial

Two Codex assistants used the hosted tools on a disposable service with invented
questions and a test client. One was asked only to flag a gap. The other was asked
only to open the desk after a browser save. Each produced an explanation, flashcards
and a podcast script. The trial inserted a wrong flashcard in each submission.
Both assistants corrected it and checked the correction before the bundle appeared.
The questions stayed open. This tested the handoff and the second check with those
two examples. It does not measure general accuracy or establish which chat clients
accept follow-up messages.
