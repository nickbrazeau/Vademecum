# 0050. Leaving: what a resident takes along, what is deleted and what stays

Built on 26 December 2026. It adds to [ADR 0010](0010-tenancy-by-workspace-per-learner.md) and [ADR 0047](0047-hosted-in-a-virtual-machine-behind-a-tunnel.md), and it changes one sentence of ADR 0010: deletion is no longer only the learner's act.

## Why

Residents leave every summer. Until now the last day closed the desk completely, also for someone who had not saved their records yet. The operator had no way to remove a person. A restore has to repeat what was deleted since the copy was made. Deletion also has to reach the database file itself, and the log of changes, which only the personal product needs, has no place in the hosted one.

## Decision

1. **After the last day the desk still opens for one thing.** A resident who has graduated or whose last day has passed can sign in, download their records and delete them, and nothing else. Their assistant gets nothing. A suspended account, and every account of a suspended site, can open no record at all. The last day counts in full: access ends at noon UTC on the day after it, which is early morning in America.
2. **The download is made for a person.** It comes as a data file or as a page to read and print. It holds everything the resident wrote and every study bundle. Of each bundle it says what the desk would say, and it marks each line that is the assistant's own. It names what is not in it. A test fails when a new table or column is neither in the download nor on that list.
3. **Deleting everything is one step.** Every session ends first. Then a mark is written, and the folder with the records leaves the others in a single move. If the machine stops in between, either all of it is still there or only remains that the next start clears. Only the desk in a browser can do it, never an assistant. The sign-in page then says once what remains.
4. **What is deleted is overwritten.** The words of a deleted question are overwritten in the database file, and the hosted copy keeps no log of changes. It drops the triggers that write that log each time a workspace opens. A later migration that replaces one of them has to use `DROP TRIGGER IF EXISTS`.
5. **The operator can remove a person.** `./scripts/host.sh remove HANDLE` deletes the records, the sign-in, every session and the assistants that only this person approved, after the handle was typed once more. It is for someone who asks for it, and for the end of the time the program keeps records, once that is decided. It shows the operator nothing of the records. The enrollment stays as an ended one under a random number, because ended enrollments still count.
6. **A restored copy does not bring anyone back.** Each deletion leaves a mark outside every database: a random account number, the time, and whether the person went or only the records. Marks are never part of a copy and are not cleared, because a copy on another disk can be older than any limit. A restore repeats in the copy what ended since it was made: deletions, removals, suspensions, graduations, earlier last days, replaced passphrases, used codes, and library texts taken out of use. Of two passphrases, the one chosen last counts. Where the machine cannot know, for example after its records were lost or when the copy is older than its first mark, the desk stays off until the operator has looked.
7. **Anyone can read what is kept.** The page `/what-is-kept` says in plain words what Vademecum stores, who can open it, what an assistant gets, how long copies last and how to leave. It needs no sign-in. The sign-in pages and the foot of the desk link to it.
8. **The hosted copy answers only what is on a written list.** The hosted service excludes six routes used only by the personal workspace. A test compares the allowed routes with the ones the server actually exposes.

## What this does not do

- **Copies keep what was deleted for a while.** In the machine that is 14 days. On the Mac it is about three weeks with one sealed copy a week. On a second disk it lasts until the first copy that reaches it after two weeks, because there only the newest always stays. Time Machine keeps the encrypted copies longer. While someone's records are damaged, the last copies that hold them in good order stay until that is settled.
- A single question that someone deleted after a copy was made returns with that copy. Only a deletion of everything leaves a mark.
- The times of sign-ins, and the server's log of requests with the random numbers of questions, are gone after about a month. They hold no words. The times at which someone registered, connected an assistant or chose a new passphrase stay until the operator removes the person. A restore needs the last of these to know which passphrase counts.
- What an assistant has read stays in its conversation.
- A note that a library text is out of date stays in the director's list after the resident who set it off has left. It holds no name and no question.
- Nothing is deleted by itself. How long the records of former residents may stay is for the program and the institution to decide.
