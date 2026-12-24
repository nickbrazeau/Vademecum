"""Improvement Finder evidence, topic by topic.

Improvement areas originate only from resident flags and parsed exam-report
areas. Board questions and flashcards are reinforcement evidence for an area
already identified there. Only flags and reports affect standing. A topic's
standing is a simple sum of those signals, described as weak, mixed or
strong with the reasons beside it. It describes; it assigns nothing.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from typing import Any

from . import map as map_store
from . import terminology
from .flags import UNSORTED_TOPIC

MAX_EVIDENCE = 6


def _label(score: float) -> str:
    if score <= -0.5:
        return "weak"
    if score >= 0.5:
        return "strong"
    return "mixed"


def _areas(connection: sqlite3.Connection, *, link_names: bool) -> dict[str, dict[str, Any]]:
    """Evidence per topic. With `link_names`, "DKA" and "Diabetic ketoacidosis" are one topic under the newest label."""
    topics: dict[str, dict[str, Any]] = {}
    labels: dict[str, str] = {}

    def area(name: str) -> dict[str, Any]:
        label = labels.setdefault(terminology.same(name), name) if link_names else name
        entry = topics.setdefault(label, {
            "names": [], "missed": [], "flags": [], "areas": [], "flag_count": 0, "answered": 0, "correct": 0, "again": 0,
        })
        if name not in entry["names"]:
            entry["names"].append(name)
        return entry

    for row in connection.execute(
        "SELECT topic, text FROM knowledge_gap_flags WHERE status = 'open' AND topic IS NOT NULL AND topic != '' ORDER BY created_at DESC"
    ).fetchall():
        if row["topic"].casefold() == UNSORTED_TOPIC:
            continue
        entry = area(row["topic"])
        if len(entry["flags"]) < MAX_EVIDENCE:
            entry["flags"].append(row["text"])
        entry["flag_count"] += 1

    for row in connection.execute(
        "SELECT a.topic, a.standing, a.quote FROM exam_areas a JOIN exam_reports r ON r.id = a.report_id WHERE r.status = 'parsed' ORDER BY r.created_at DESC"
    ).fetchall():
        entry = area(row["topic"])
        if len(entry["areas"]) < MAX_EVIDENCE:
            entry["areas"].append({"standing": row["standing"], "quote": row["quote"]})
    return topics


def _personal_history(
    connection: sqlite3.Connection, topics: dict[str, dict[str, Any]]
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    # These signals can reinforce an area the resident or an exam report already
    # identified, but must never discover a new improvement area by themselves.
    for row in connection.execute(
        "SELECT q.topic, q.stem, a.correct FROM board_attempts a JOIN board_questions q ON q.id = a.question_id ORDER BY a.created_at DESC"
    ).fetchall():
        if row["topic"] not in topics:
            continue
        entry = topics[row["topic"]]
        entry["answered"] += 1
        if row["correct"]:
            entry["correct"] += 1
        elif len(entry["missed"]) < MAX_EVIDENCE and row["stem"] not in entry["missed"]:
            entry["missed"].append(row["stem"])

    for row in connection.execute(
        "SELECT c.topic, COUNT(*) AS n FROM flashcard_reviews r JOIN flashcards c ON c.id = r.card_id WHERE r.rating = 'again' GROUP BY c.topic"
    ).fetchall():
        if row["topic"] in topics:
            topics[row["topic"]]["again"] += int(row["n"])

    page_specialty = {
        row["topic"]: row["specialty_id"]
        for row in connection.execute("SELECT topic, specialty_id FROM encyclopedia_entries WHERE specialty_id IS NOT NULL").fetchall()
    }

    # The learner model's reading of each topic (ADR 0031): still forming, fading, holding.
    from . import learner

    known = learner.model(connection)
    unit_state = {unit["key"]: unit for unit in known["units"]}

    states = {}
    for topic in topics:
        unit = unit_state.get(known["by_name"].get(topic.casefold(), ""))
        if unit is not None:
            states[topic] = {"state": unit["state"], "label": unit["state_label"], "recall": unit["recall"], "next": unit["next"]}
    return page_specialty, states


def strengths(connection: sqlite3.Connection, *, include_legacy: bool = True) -> dict[str, Any]:
    topics = _areas(connection, link_names=not include_legacy)
    if not topics:
        return {"specialties": [], "topic_count": 0}
    page_specialty, states = _personal_history(connection, topics) if include_legacy else ({}, {})
    assigned = map_store.topic_specialties(connection)
    specialties = map_store.list_specialties(connection)
    shaped: list[dict[str, Any]] = []
    for topic, entry in topics.items():
        reasons: list[str] = []
        score = 0.0
        if entry["answered"]:
            reasons.append(f"Board questions: {entry['correct']} of {entry['answered']} right.")
        if entry["again"]:
            reasons.append(f"Flashcards asked for again {entry['again']} time{'s' if entry['again'] != 1 else ''}.")
        flag_count = entry["flag_count"]
        if flag_count:
            score -= min(1.5, 0.5 * flag_count)
            reasons.append(f"{flag_count} open flag{'s' if flag_count != 1 else ''}.")
        for area in entry["areas"]:
            if area["standing"] == "below":
                score -= 1.0
                reasons.append(f"Exam report: below the mark (“{area['quote']}”).")
            elif area["standing"] == "above":
                score += 1.0
                reasons.append(f"Exam report: above the mark (“{area['quote']}”).")
            else:
                reasons.append("Exam report places this area at the benchmark.")
        specialty = next((assigned[name] for name in entry["names"] if name in assigned), None)
        specialty_id = specialty.id if specialty is not None else page_specialty.get(topic)
        if specialty_id is None:
            matched = map_store.specialty_for(topic, assigned, specialties)
            specialty_id = matched.id if matched is not None else None
        shaped.append(
            {
                "topic": topic,
                "specialty_id": specialty_id,
                "score": round(max(-3.0, min(3.0, score)), 2),
                "label": _label(score),
                "reasons": reasons,
                "evidence": {"missed_questions": entry["missed"], "flags": entry["flags"], "exam_areas": entry["areas"]},
                "learner": states.get(topic),
            }
        )

    names = {entry.id: entry.name for entry in specialties}
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in shaped:
        grouped[item["specialty_id"] or "other"].append(item)
    out = []
    for specialty_id, items in grouped.items():
        items.sort(key=lambda item: item["score"])
        total = sum(item["score"] for item in items) / len(items)
        out.append(
            {
                "id": specialty_id,
                "name": names.get(specialty_id, "Other topics"),
                "score": round(total, 2),
                "label": _label(total),
                "weak": sum(1 for item in items if item["label"] == "weak"),
                "strong": sum(1 for item in items if item["label"] == "strong"),
                "topics": items,
            }
        )
    out.sort(key=lambda group: group["score"])
    return {"specialties": out, "topic_count": len(shaped)}
