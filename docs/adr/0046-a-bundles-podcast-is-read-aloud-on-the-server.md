# 0046. A bundle's podcast is read aloud on the server

Accepted 23 December 2026. The program director asked for a podcast with good speech. This completes the podcast in [ADR 0045](0045-gap-bundles-built-from-sources.md), which delivered a script only. It reuses the voices of [ADR 0027](0027-podcast-audio-in-the-cloud-copy.md) for the hosted profile.

## Decision

The server reads the script of a ready bundle aloud in two voices and gives the resident a recording. It uses [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), an open speech model that runs on the server's own processor. No service is called, no key exists and nothing is sent anywhere. The script beside the player is what was checked. The recording is made from it.

### Saying medicine correctly

Kokoro is usually given its sounds by a general speech program that guesses at unfamiliar words. It guessed badly at medicine. Each word is now looked up, best source first:

1. the program's own list of about a thousand medical words, `model/medical_words.tsv`, which a person can read and correct;
2. initials, said letter by letter;
3. the dictionary the voices were trained with;
4. a sound-alike spelling the assistant supplied for a word in this one script, which is used for that script only;
5. a guess, for whatever is left.

Doses, units, ranges and abbreviations are written out before they are spoken, so "0.1 units/kg/hr" is read as a dose.

### Making and keeping a recording

- One recording is made at a time for the whole server, by a separate low-priority process, so that speech never holds up a request. Its script arrives on standard input. Nothing of it is logged.
- The recording is an MP3 of about half a megabyte a minute, in the resident's own folder. It is a copy of the script in another form, so no record of it is kept and backups leave it out. If it is missing it is made again. After a failure it is tried again, ten minutes later at the earliest.
- It goes when the gap is cleared, reworded or deleted, when a newer bundle has passed its second check, and with the workspace. The bundle of a cleared gap can still be read as text.
- It plays only in the resident's own browser. An assistant never receives it, and the address refuses an assistant's session.
- Without the voices the bundle still works. The desk shows the script and says that audio is not available on that server.

`scripts/voices.sh` fetches the voices once, about 360 MB, and checks each file against a recorded digest. `VADEMECUM_VOICES_DIR` says where they are.

## What was measured

An independent speech recogniser listened to the same script read the old and the new way.

| | Before | Now |
| --- | --- | --- |
| Words it heard wrong | 11.5% | 5.6% |
| Medical terms it heard right, of 69 | 59 | 61 |

The old way also misread doses. The remaining differences look like the recogniser's own spelling. It then heard 855 words from the list, one at a time, and recognised 740 clearly. No word needed a change.

On the hosted machine (four processor cores) a 2½-minute episode took 35 seconds to make. A 20-minute episode took 4½ minutes, with the service at 1.4 GB of memory. Another resident's requests took 8 milliseconds at the median meanwhile and 41 at worst.

## Limits

- American English only.
- The recording does not say which lines come from the assistant alone. The script marks them, and the page says so beside the player.
- A new drug name can still be said wrongly. Add it to `medical_words.tsv`, [commit that](../hosting.md#keep-it-healthy) and run `./scripts/host.sh deploy`. Recordings made after that release say it right. Those that exist already stay as they are.
- A recogniser is not a listener. Residents should say when a word sounds wrong.
- Several long episodes asked for at once wait their turn. At the pilot's full size this needs a faster server or a queue that says how long.
