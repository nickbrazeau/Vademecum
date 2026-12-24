"""An opt-in, site-local weekly topic board for the single-process pilot.

A contribution is one choice from a fixed vocabulary. There is no row per vote,
no stored (person, topic) pair, no raw text, no history and no on-disk state.
A restart loses the board. Never merge counts from multiple workers.
"""

from __future__ import annotations

import hashlib
import secrets
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from threading import Lock

TOPICS = (
    "Ambulatory medicine", "Cardiology", "Clinical reasoning", "Critical care",
    "Endocrinology", "Evidence appraisal", "Gastroenterology", "Geriatrics",
    "Hematology", "Hospital medicine", "Infectious diseases", "Medical education",
    "Nephrology", "Neurology", "Oncology", "Pulmonary medicine", "Rheumatology",
)
MIN_GROUP = 5
MIN_PARTICIPANTS = 12
WEEK = timedelta(days=7)
DELAY = timedelta(days=1)


def now() -> datetime:
    return datetime.now(timezone.utc)


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


@dataclass
class _Week:
    salt: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)
    seen: set[bytes] = field(default_factory=set, repr=False)
    counts: Counter[str] = field(default_factory=Counter, repr=False)

    def token(self, account: str) -> bytes:
        return hashlib.sha256(self.salt + account.encode()).digest()

    def close(self) -> tuple[str, ...]:
        total = len(self.seen)
        if total < MIN_PARTICIPANTS:
            return ()
        # Suppress the complement as well. A unanimous small program must
        # never reveal what every member chose. Fixed order, no ranking.
        return tuple(t for t in TOPICS if MIN_GROUP <= self.counts[t] <= total - MIN_GROUP)


class ReviewTopics:
    def __init__(self) -> None:
        self._lock = Lock()
        self._current: dict[tuple[str, date], _Week] = {}
        self._closed: dict[tuple[str, date], tuple[str, ...]] = {}

    def _rotate(self, day: date) -> date:
        visible = week_start(day - DELAY) - WEEK
        for key in list(self._current):
            if key[1] < week_start(day):
                self._closed[key] = self._current.pop(key).close()
        for key in list(self._closed):
            if key[1] < visible:
                del self._closed[key]
        return visible

    def read(self, site: str, account: str, day: date) -> tuple[list[str], bool]:
        with self._lock:
            visible = self._rotate(day)
            batch = self._current.get((site, week_start(day)))
            contributed = batch is not None and batch.token(account) in batch.seen
            return list(self._closed.get((site, visible), ())), contributed

    def contribute(self, site: str, account: str, topic: str, day: date) -> bool:
        if topic not in TOPICS:
            raise ValueError("Choose a listed topic.")
        with self._lock:
            self._rotate(day)
            key = (site, week_start(day))
            if key not in self._current:
                self._current[key] = _Week()
            batch = self._current[key]
            token = batch.token(account)
            if token in batch.seen:
                return False
            batch.seen.add(token)
            batch.counts[topic] += 1
            return True
