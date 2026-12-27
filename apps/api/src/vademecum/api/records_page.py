"""A resident's records as one page to read, print and keep.

It is built from the same download as the JSON, so the two agree. It has no script and no outside address, so it opens the
same way years from now. Every word that someone wrote is escaped.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from html import escape

MARK = "In a study bundle, a line marked “From your assistant” does not quote your program's library. Vademecum did not check it."
OWN = ' <span class="own">From your assistant</span>'
ELSEWHERE = (
    "The papers found for your literature topics, the titles of library texts that your assistant read but did not quote, how to "
    "say the hard words in your podcasts, and your settings. The data file has them."
)
STYLE = """
:root { color-scheme: light dark; --fg: #182f45; --bg: #ffffff; --muted: #536271; --line: #dcd7cc; --accent: #17665f; }
@media screen and (prefers-color-scheme: dark) {
  :root { --fg: #e1edf6; --bg: #14161a; --muted: #acbac7; --line: #2b2f36; --accent: #86d2c2; }
}
body { max-width: 44rem; margin: 0 auto; padding: 2rem 1.25rem 4rem; font: 16px/1.6 system-ui, sans-serif;
  color: var(--fg); background: var(--bg); overflow-wrap: anywhere; }
h1 { font-size: 1.7rem; }
h2 { font-size: 1.35rem; margin-top: 3rem; border-bottom: 1px solid var(--line); }
h3 { font-size: 1.15rem; margin: 2.5rem 0 0; }
h4, h5 { font-size: 1rem; margin: 1.25rem 0 .25rem; }
p { margin: .4rem 0; }
li { margin-bottom: .75rem; }
a { color: var(--accent); }
.written { white-space: pre-wrap; }
.small, .own { color: var(--muted); font-size: .9rem; }
.own { border: 1px solid var(--muted); border-radius: .3rem; padding: 0 .35rem; }
.about { border-left: 3px solid var(--accent); padding-left: .75rem; }
@media print {
  body { max-width: none; padding: 0; font-size: 11pt; }
  nav { display: none; }
  h2, h3, h4, h5 { break-after: avoid; }
  li, .line { break-inside: avoid; }
}
"""


def page(records: dict) -> str:
    about, tables = records["vademecum_export"], defaultdict(list, records["tables"])
    asked = {question["id"]: question["topic"] or question["text"] for question in tables["knowledge_gap_flags"]}
    reports = {report["id"]: report["display_name"] for report in tables["exam_reports"]}
    parts = {
        "Questions": "".join(
            _question(one, tables["gap_bundles"], tables["gap_questions"]) for one in _newest(tables["knowledge_gap_flags"])),
        "Goals": _list(map(_goal, _newest(tables["resident_plan_items"]))),
        "Exam scores": _list(map(_score, _newest(tables["board_scores"]))),
        "Report lines": _list(_report_line(area, reports[area["report_id"]]) for area in _newest(tables["exam_areas"])),
        "Learning notes": "".join(map(_notes, tables["learner_profile"])),
        "Literature topics": _list(map(_topic, _newest(tables["literature_topics"]))),
        "History": _list(_event(event, asked[event["flag_id"]]) for event in _newest(tables["learning_events"])),
    }
    shown = [(name, name.replace(" ", "-"), body) for name, body in parts.items() if body]
    links = " · ".join(f'<a href="#{place}">{name}</a>' for name, place, _ in shown)
    sections = "".join(f'<section id="{place}"><h2>{name}</h2>{body}</section>' for name, place, body in shown)
    made = f"Made on {_day(about['made_at'])}. Dates are in universal time (UTC)."
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Your Vademecum records</title>
<style>{STYLE}</style>
</head>
<body>
<main>
<h1>Your Vademecum records</h1>
{_text(about["what_this_is"])}
{_text(MARK)}
{_text(made)}
{_text("Not in it:")}
{_list(map(escape, (*about["not_in_it"], ELSEWHERE)))}
{f"<nav>{links}</nav>" if shown else _text("There is nothing in it yet.")}
{sections}
</main>
</body>
</html>
"""


def _day(moment: str) -> str:
    """"2026-12-26T09:30:00.000Z" as "December 26, 2026". A date that someone wrote their own way stays as it is."""
    try:
        when = datetime.fromisoformat(moment)
    except ValueError:
        return moment
    return f"{when:%B} {when.day}, {when.year}"


def _newest(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda row: row["created_at"], reverse=True)


def _text(words: str, kind: str = "written") -> str:
    return f'<p class="{kind}">{escape(words)}</p>' if words else ""


def _list(items: Iterable[str], kind: str = "ul") -> str:
    inside = "".join(f"<li>{item}</li>" for item in items)
    return inside and f"<{kind}>{inside}</{kind}>"


def _question(question: dict, bundles: list[dict], practice: list[dict]) -> str:
    written, changed, cleared = question["created_at"], question["updated_at"], question["addressed_at"]
    dates = (f"Cleared on {_day(cleared)}. " if cleared else "Open. ") + f"Written on {_day(written)}."
    if changed[:10] not in (written[:10], (cleared or "")[:10]):
        dates += f" Changed on {_day(changed)}."
    own = [bundle for bundle in bundles if bundle["flag_id"] == question["id"]]
    built = "".join(_bundle(bundle, [one for one in practice if one["bundle_id"] == bundle["id"]]) for bundle in _newest(own))
    return (
        f'<article><h3>{escape(question["topic"] or "Your question")}</h3>{_text(question["text"])}{_text(dates, "small")}'
        f'{built or _text("No study bundle.", "small")}</article>')


def _bundle(bundle: dict, practice: list[dict]) -> str:
    def said(line: dict, words: str) -> str:
        return escape(words) + (OWN if "note" in line else "")

    built = escape(_day(bundle["created_at"]))
    explanation = _list((
        said(line, line["text"]) + (_text(f"From {line['source']}: “{line['quote']}”", "small") if line["source"] else "")
        for line in bundle["explanation"]), "ol")
    outdated = "".join(
        "<p>" + escape(f"Your assistant found “{source['title']}” out of date and wrote instead: {fact}") + OWN + "</p>"
        for source in bundle["sources"] for fact in source["found_out_of_date"])
    cards = _list((f"<b>{escape(card['front'])}</b><br>{said(card, card['back'])}" for card in bundle["flashcards"]), "ol")
    script = "".join(
        f'<p class="line"><b>Host {escape(line["speaker"])}</b> {said(line, line["text"])}</p>' for line in bundle["podcast_script"])
    return (
        f"<h4>Study bundle, built on {built}</h4>{_text(bundle['about'], 'about')}"
        f"<h5>Explanation</h5>{explanation}{outdated}<h5>Flashcards</h5>{cards}<h5>Podcast script</h5>{script}"
        f"{''.join(map(_practice, practice))}")


def _practice(question: dict) -> str:
    choices = "".join(
        f'<p class="line"><b>{escape(choice["letter"])}</b> {escape(choice["text"])}</p>{_text(choice["why"], "small")}'
        for choice in question["choices"])
    result = f"Best choice: {question['answer']}."
    if question["chosen"]:
        result += f" You chose {question['chosen']} on {_day(question['answered_at'])}."
    rests = f"It rests on these statements of the explanation: {', '.join(map(str, question['rests_on']))}."
    return (
        f"<h5>Practice question {question['number']}</h5>{_text(question['about'], 'about')}{_text(question['stem'])}"
        f"{_text(question['lead_in'])}{choices}{_text(result)}{_text(rests, 'small')}")


def _goal(goal: dict) -> str:
    due = f" Due {_day(goal['due_on'])}." if goal["due_on"] else ""
    dates = f"{goal['status'].capitalize()}. Written on {_day(goal['created_at'])}.{due}"
    return escape(goal["title"]) + _text(goal["description"]) + _text(dates, "small")


def _score(score: dict) -> str:
    number = "" if score["score_value"] is None else f"{score['score_value']:g} "
    day = f"Taken on {_day(score['taken_on'])}" if score["taken_on"] else f"Written on {_day(score['created_at'])}"
    return f"<b>{escape(score['exam_name'])}</b> {escape(number + score['score_label'])}" + _text(day, "small")


def _report_line(area: dict, report: str) -> str:
    return f"<b>{escape(area['topic'])}</b>, {escape(area['standing'])} the mark" + _text(f"{report}: “{area['quote']}”", "small")


def _notes(profile: dict) -> str:
    return _text(profile["preferences"]) + _text(f"Podcast length: about {profile['podcast_minutes']} minutes", "small")


def _topic(topic: dict) -> str:
    return escape(topic["label"]) + _text(f"Search words: {topic['query']}", "small")


def _event(event: dict, question: str) -> str:
    """A review is written when a question is cleared while its bundle is ready. A practice question leaves its result."""
    outcome = event["outcome"].replace("_", " ")
    done = {"review": "Cleared with its study bundle", "practice": f"Practice question, {outcome}"}.get(
        event["event_type"], f"{event['event_type']}, {outcome}".capitalize())
    return escape(f"{_day(event['created_at'])}: {done}") + _text(question, "small")
