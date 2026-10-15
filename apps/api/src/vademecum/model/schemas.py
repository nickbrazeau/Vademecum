"""JSON output schemas for every model turn.

Each is `additionalProperties: false` with explicit lengths and enums, and is
sent as the turn's `outputSchema` *and* validated again locally on the way back
(``appserver.turns.validate_against``). Constraining generation is not the same
as trusting the result.

What no schema here has a field for is as deliberate as what it does: there is
no `verified`, no `confidence`, no `certainty`, no `guideline_grade`. A model
cannot assert that a claim is established, because there is nowhere for it to
say so. Support is decided by ``storage.learning.support_for`` from records that
had to be earned.
"""

from __future__ import annotations

from typing import Any

MAX_CLAIM = 400
MAX_DETAIL = 1200
MAX_QUOTE = 400
MAX_TOPIC = 60
MAX_PROMPT = 600
MAX_ANSWER = 1600
MAX_RUBRIC = 1200
MAX_FEEDBACK = 1200

MAX_POINTS_PER_BATCH = 12
MAX_QUESTIONS_PER_POINT = 2


def _string(maximum: int) -> dict[str, Any]:
    return {"type": "string", "maxLength": maximum}


# --- synthesis ---------------------------------------------------------------
#
# `excerpt_id` is the opaque handle the prompt gave for each excerpt. The model
# never sees a source id, a filename path, or a segment id; it answers with the
# handle, and the caller maps it back. A handle it invented maps to nothing and
# the citation is dropped.

CITATION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["excerpt_id", "quote"],
    "properties": {
        "excerpt_id": _string(40),
        # Must appear verbatim in that excerpt. Checked against the stored text,
        # not taken on trust (storage.learning.quote_matches_stored_text).
        "quote": _string(MAX_QUOTE),
    },
}

QUESTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["prompt", "reference_answer", "rubric", "citations"],
    "properties": {
        "prompt": _string(MAX_PROMPT),
        "reference_answer": _string(MAX_ANSWER),
        "rubric": _string(MAX_RUBRIC),
        "citations": {
            "type": "array",
            "minItems": 1,
            "maxItems": 4,
            "items": CITATION_SCHEMA,
        },
    },
}

POINT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["claim", "detail", "topics", "citations", "unclear", "questions"],
    "properties": {
        "claim": _string(MAX_CLAIM),
        "detail": _string(MAX_DETAIL),
        "topics": {
            "type": "array",
            "maxItems": 5,
            "items": _string(MAX_TOPIC),
        },
        "citations": {
            "type": "array",
            "minItems": 1,
            "maxItems": 6,
            "items": CITATION_SCHEMA,
        },
        # The only thing the model may say about certainty, and it can only
        # lower it: `true` means the material was unclear. There is no field in
        # which it can claim a thing is established.
        "unclear": {"type": "boolean"},
        "questions": {
            "type": "array",
            "maxItems": MAX_QUESTIONS_PER_POINT,
            "items": QUESTION_SCHEMA,
        },
    },
}

SYNTHESIS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["points", "search_topics"],
    "properties": {
        "points": {
            "type": "array",
            "maxItems": MAX_POINTS_PER_BATCH,
            "items": POINT_SCHEMA,
        },
        # Short public topic words for the literature check. These are the ONLY
        # thing derived from the material that may leave for a provider, and
        # they are validated and length-capped before they can.
        "search_topics": {
            "type": "array",
            "maxItems": 6,
            "items": _string(MAX_TOPIC),
        },
    },
}


# --- evidence verification ---------------------------------------------------
#
# One claim against one retrieved record. The model is given the record's own
# title and abstract as supplied text and must quote from THAT text; the caller
# then checks the quote really is in it. A relation without a locatable quote is
# discarded, which is what makes a fabricated PMID worthless here.

EVIDENCE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["relation", "quote", "reasoning"],
    "properties": {
        "relation": {
            "type": "string",
            "enum": ["supports", "contradicts", "unclear", "unrelated"],
        },
        "quote": _string(MAX_QUOTE),
        "reasoning": _string(600),
    },
}


# --- question assessment -----------------------------------------------------
#
# The second, independent gate (see storage/learning.py). This turn sees the
# question, its reference answer, its rubric and the cited passage, and judges
# whether the passage actually supports the answer -- a different question from
# "is the quote real", which the caller has already checked mechanically.

ASSESSMENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "problems", "notes"],
    "properties": {
        "verdict": {"type": "string", "enum": ["sound", "unsound"]},
        "problems": {
            "type": "array",
            "maxItems": 5,
            "items": {
                "type": "string",
                "enum": [
                    "answer_not_in_passage",
                    "question_ambiguous",
                    "question_unanswerable",
                    "answer_incomplete",
                    "answer_unsafe",
                    "rubric_mismatch",
                    "patient_specific",
                ],
            },
        },
        "notes": _string(600),
    },
}


# --- grading -----------------------------------------------------------------

GRADING_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "outcome",
        "feedback",
        "strengths",
        "missing_or_unsafe",
        "improved_answer",
        "uncertainty",
    ],
    "properties": {
        "outcome": {
            "type": "string",
            "enum": ["correct", "partially_correct", "incorrect", "unable_to_grade"],
        },
        "feedback": _string(MAX_FEEDBACK),
        "strengths": _string(MAX_FEEDBACK),
        "missing_or_unsafe": _string(MAX_FEEDBACK),
        "improved_answer": _string(MAX_ANSWER),
        # The reference-gap flag AGENTS.md requires: set when the rubric did not
        # cover what the learner said, so a low mark is not read as a verdict.
        "uncertainty": _string(600),
    },
}


# --- exam reports (ADR 0020) ----------------------------------------------------
#
# A score report read into content areas. `quote` must appear verbatim in the
# report's own text (checked by the server); `specialty` is one of the ids the
# prompt lists, or "" when none fits. Nothing here is a judgement about the
# learner: it is what the report says, located.

MAX_AREAS_PER_REPORT = 60

AREA_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["topic", "specialty", "standing", "quote", "note"],
    "properties": {
        "topic": _string(MAX_TOPIC),
        "specialty": _string(40),
        "standing": {"type": "string", "enum": ["below", "at", "above"]},
        "quote": _string(200),
        "note": _string(200),
    },
}

REPORT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["areas"],
    "properties": {
        "areas": {"type": "array", "maxItems": MAX_AREAS_PER_REPORT, "items": AREA_SCHEMA},
    },
}


# --- filing flags (ADR 0021) --------------------------------------------------------

MAX_FLAGS_PER_FILING = 50

FILED_FLAG_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["id", "topic", "specialty"],
    "properties": {
        "id": _string(64),
        "topic": _string(MAX_TOPIC),
        "specialty": _string(40),
    },
}

FLAGS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["flags"],
    "properties": {
        "flags": {"type": "array", "maxItems": MAX_FLAGS_PER_FILING, "items": FILED_FLAG_SCHEMA},
    },
}


# --- a case's study notes (ADR 0022) ---------------------------------------------
#
# Each teaching point carries the verbatim quote it rests on; the server drops
# a point whose quote is not in the public text, so a title alone yields no
# points, only think-first prompts. There is no field for a diagnosis.

MAX_CASE_POINTS = 6
MAX_CASE_PROMPTS = 4

CASE_POINT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["point", "quote"],
    "properties": {
        "point": _string(300),
        "quote": _string(MAX_QUOTE),
    },
}

# --- an encyclopedia page (ADR 0023) ---------------------------------------------
#
# Every paragraph names the point handles it rests on; the server drops a
# paragraph whose handles it cannot map, so nothing on a page is unsourced.

# A page is a subject now, with a section per aspect (feedback of 11 October).
MAX_ENTRY_SECTIONS = 10
MAX_ENTRY_PARAGRAPHS = 5

ENTRY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "summary", "specialty", "sections"],
    "properties": {
        "title": _string(120),
        "summary": _string(600),
        "specialty": _string(40),
        "sections": {
            "type": "array",
            "maxItems": MAX_ENTRY_SECTIONS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["heading", "paragraphs"],
                "properties": {
                    "heading": _string(80),
                    "paragraphs": {
                        "type": "array",
                        "maxItems": MAX_ENTRY_PARAGRAPHS,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["text", "points", "records"],
                            "properties": {
                                "text": _string(900),
                                "points": {"type": "array", "maxItems": 8, "items": _string(16)},
                                # Literature abstracts the paragraph draws on, by handle; the
                                # server maps them to stored records or drops them.
                                "records": {"type": "array", "maxItems": 6, "items": _string(16)},
                            },
                        },
                    },
                },
            },
        },
    },
}


# --- board questions (ADR 0023) ----------------------------------------------------
#
# Single best answer, five options, one key. The explanation cites point
# handles from the page; a question without a mappable handle is held.

MAX_BOARD_QUESTIONS = 5

BOARD_QUESTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["stem", "options", "answer", "explanation", "objective", "points"],
    "properties": {
        "stem": _string(1500),
        "options": {"type": "array", "minItems": 5, "maxItems": 5, "items": _string(240)},
        "answer": {"type": "string", "enum": ["A", "B", "C", "D", "E"]},
        "explanation": _string(1500),
        "objective": _string(240),
        "points": {"type": "array", "maxItems": 6, "items": _string(16)},
    },
}

BOARD_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["questions"],
    "properties": {
        "questions": {"type": "array", "maxItems": MAX_BOARD_QUESTIONS, "items": BOARD_QUESTION_SCHEMA},
    },
}


# --- flashcards (ADR 0024) ----------------------------------------------------------

MAX_FLASHCARDS = 8

FLASHCARD_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["cards"],
    "properties": {
        "cards": {
            "type": "array",
            "maxItems": MAX_FLASHCARDS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["front", "back", "points"],
                "properties": {
                    "front": _string(240),
                    "back": _string(600),
                    "points": {"type": "array", "maxItems": 6, "items": _string(16)},
                },
            },
        },
    },
}


# --- the Socratic tutor (ADR 0025) ----------------------------------------------------
#
# One reply per exchange: the next open question and which probe it serves,
# a sentence acknowledging the last answer without giving the answer away,
# and -- only when done -- the assessment: prose, and a rubric scored on the learner's own
# words (feedback of 12 October). The total is added up by the server, never by the model.

SOCRATIC_RUBRIC_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["domain", "score", "evidence", "full_credit", "reason"],
    "properties": {
        "domain": {"type": "string", "enum": ["differential", "knowledge", "treatment"]},
        # 0-4 against the stated anchors; -1 when the area was not asked or not answered.
        "score": {"type": "integer", "minimum": -1, "maximum": 4},
        "evidence": _string(300),
        "full_credit": _string(300),
        "reason": _string(300),
    },
}

SOCRATIC_ASSESSMENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["differential", "treatment", "knowledge_strengths", "knowledge_gaps", "summary", "rubric"],
    "properties": {
        "differential": _string(400),
        "treatment": _string(400),
        "knowledge_strengths": _string(400),
        "knowledge_gaps": {"type": "array", "maxItems": 5, "items": _string(120)},
        "summary": _string(600),
        "rubric": {"type": "array", "maxItems": 3, "items": SOCRATIC_RUBRIC_ITEM},
    },
}

SOCRATIC_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["acknowledgement", "question", "probe", "done", "assessment"],
    "properties": {
        "acknowledgement": _string(400),
        "question": _string(400),
        "probe": {"type": "string", "enum": ["differential", "treatment", "knowledge", "wrap_up"]},
        "done": {"type": "boolean"},
        "assessment": SOCRATIC_ASSESSMENT_SCHEMA,
    },
}


SOCRATIC_REVIEW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "topic", "assessment"],
    "properties": {
        "title": _string(120),
        "topic": _string(120),
        "assessment": SOCRATIC_ASSESSMENT_SCHEMA,
    },
}


# Topics ready in advance (feedback of 13 October): for each topic handed over, a case and a
# guideline review, each with its opening line. The handle is one the server gave (T1, T2).
MAX_SOCRATIC_OPENINGS = 16

SOCRATIC_OPENINGS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["openings"],
    "properties": {
        "openings": {
            "type": "array",
            "maxItems": MAX_SOCRATIC_OPENINGS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["handle", "kind", "title", "opening"],
                "properties": {
                    "handle": _string(8),
                    "kind": {"type": "string", "enum": ["case", "guideline"]},
                    "title": _string(120),
                    "opening": _string(1000),
                },
            },
        },
    },
}


# --- the podcast (ADR 0025) --------------------------------------------------

MAX_PODCAST_PRONUNCIATIONS = 60
MAX_PODCAST_LINES = 80

PODCAST_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "lines", "takeaways", "pronunciations"],
    "properties": {
        "title": _string(120),
        "lines": {
            "type": "array",
            "maxItems": MAX_PODCAST_LINES,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["speaker", "text"],
                "properties": {"speaker": {"type": "string", "enum": ["A", "B"]}, "text": _string(700)},
            },
        },
        "takeaways": {"type": "array", "maxItems": 5, "items": _string(200)},
        # Hard medical words in the script, each with a sound-alike spelling (feedback of 13 October).
        "pronunciations": {
            "type": "array",
            "maxItems": MAX_PODCAST_PRONUNCIATIONS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["word", "sounds_like"],
                "properties": {"word": _string(60), "sounds_like": _string(120)},
            },
        },
    },
}


CASE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["one_liner", "teaching_points", "think_first", "specialty", "credit"],
    "properties": {
        "one_liner": _string(300),
        "teaching_points": {"type": "array", "maxItems": MAX_CASE_POINTS, "items": CASE_POINT_SCHEMA},
        "think_first": {"type": "array", "maxItems": MAX_CASE_PROMPTS, "items": _string(200)},
        "specialty": _string(40),
        "credit": _string(200),
    },
}


# --- subjects: pages gathered into one per subject (feedback of 11 October) --------------
#
# Both turns see page titles and topic names only, by handle; the server keeps a group or a
# placement only where every handle maps.

MAX_GROUPS = 80

GROUP_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["groups"],
    "properties": {
        "groups": {
            "type": "array",
            "maxItems": MAX_GROUPS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "pages"],
                "properties": {
                    "title": _string(120),
                    "pages": {"type": "array", "maxItems": 40, "items": _string(16)},
                },
            },
        }
    },
}

# --- the weekly review of the encyclopedia (feedback of 14 October; ADR 0039) -------------
#
# The turn sees a contents view of each page by handle -- title, summary, headings, counts,
# dates -- never a paragraph. It names pages to fold together and pages to write again with
# a short note; the fold and the compile do the writing, under their own checks.

MAX_REVIEW_MERGES = 20
MAX_REVIEW_REWRITES = 20
REVIEW_KINDS = ("update", "consolidate", "reorganise")

REVIEW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["merges", "rewrites"],
    "properties": {
        "merges": {
            "type": "array",
            "maxItems": MAX_REVIEW_MERGES,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "pages"],
                "properties": {
                    "title": _string(120),
                    "pages": {"type": "array", "maxItems": 10, "items": _string(16)},
                },
            },
        },
        "rewrites": {
            "type": "array",
            "maxItems": MAX_REVIEW_REWRITES,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["page", "kind", "note"],
                "properties": {
                    "page": _string(16),
                    "kind": {"type": "string", "enum": list(REVIEW_KINDS)},
                    "note": _string(240),
                },
            },
        },
    },
}

PLACE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["placements"],
    "properties": {
        "placements": {
            "type": "array",
            "maxItems": 80,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["topic", "page"],
                "properties": {
                    "topic": _string(16),
                    # A page handle, or an empty string for a topic that needs a page of its own.
                    "page": _string(16),
                },
            },
        }
    },
}
