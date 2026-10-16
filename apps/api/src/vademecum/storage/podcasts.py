"""Podcast episodes (ADR 0025): a script written from pages, and its audio.

An episode names the pages it was written from, holds its script as spoken
lines with a speaker each, its take-homes, the voices chosen, and -- once
rendered on the Mac -- the audio file's name beside the other stored files.
The script syncs; the audio stays where it was made, and anywhere else the
browser's own speech can read the script aloud.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from dataclasses import asdict, dataclass
from typing import Any

from ..db import transaction
from .common import NotFoundError, new_id, utc_now

STATUSES = ("draft", "scripted", "rendered", "failed")
MAX_LINES = 80
MAX_LINE_CHARS = 700
SPEAKERS = ("A", "B")


@dataclass(frozen=True)
class Episode:
    id: str
    title: str
    status: str
    status_detail: str
    entry_ids: tuple[str, ...]
    script: tuple[dict[str, str], ...]
    takeaways: tuple[str, ...]
    voices: dict[str, str]
    audio_name: str
    audio_bytes: int
    duration_seconds: int
    created_at: str
    updated_at: str
    # What the episode was written from (ADR 0026): the pages and the literature reviewed for them.
    sources: tuple[dict[str, str], ...] = ()
    # When the owner finished it; an episode listened to sits in the archive (ADR 0026).
    listened_at: str | None = None
    # Asked for in the owner's words, and voiced as soon as written (ADR 0027).
    request: str = ""
    auto_render: bool = False

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["sources"] = [dict(item) for item in self.sources]
        data["entry_ids"] = list(self.entry_ids)
        data["script"] = [dict(line) for line in self.script]
        data["takeaways"] = list(self.takeaways)
        data["voices"] = dict(self.voices)
        data["words"] = sum(len(line["text"].split()) for line in self.script)
        data["has_audio"] = bool(self.audio_name)
        data["archived"] = self.listened_at is not None
        return data


def _loads(value: str | None, fallback: Any) -> Any:
    try:
        data = json.loads(value or "")
    except ValueError:
        return fallback
    return data if isinstance(data, type(fallback)) else fallback


def _episode(row: sqlite3.Row) -> Episode:
    return Episode(
        id=row["id"],
        title=row["title"],
        status=row["status"],
        status_detail=row["status_detail"],
        entry_ids=tuple(str(x) for x in _loads(row["entry_ids"], [])),
        script=tuple(
            {"speaker": str(line.get("speaker") or "A"), "text": str(line.get("text") or "")}
            for line in _loads(row["script"], [])
            if isinstance(line, dict)
        ),
        takeaways=tuple(str(x) for x in _loads(row["takeaways"], []) if isinstance(x, str)),
        voices={str(k): str(v) for k, v in _loads(row["voices"], {}).items()},
        audio_name=row["audio_name"],
        audio_bytes=int(row["audio_bytes"]),
        duration_seconds=int(row["duration_seconds"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        sources=tuple(
            {str(k): str(v) for k, v in item.items()}
            for item in (_loads(row["sources"], []) if "sources" in row.keys() else [])
            if isinstance(item, dict)
        ),
        listened_at=row["listened_at"] if "listened_at" in row.keys() else None,
        request=str(row["request"] or "") if "request" in row.keys() else "",
        auto_render=bool(row["auto_render"]) if "auto_render" in row.keys() else False,
    )


def create_episode(
    connection: sqlite3.Connection, *, title: str, entry_ids: list[str], request: str = "", auto_render: bool = False
) -> Episode:
    episode_id = new_id("pod")
    now = utc_now()
    with transaction(connection) as tx:
        tx.execute(
            "INSERT INTO podcast_episodes (id, title, status, status_detail, entry_ids, script, takeaways, voices, audio_name, audio_bytes, duration_seconds, created_at, updated_at, request, auto_render)"
            " VALUES (?, ?, 'draft', '', ?, '[]', '[]', '{}', '', 0, 0, ?, ?, ?, ?)",
            (episode_id, title[:120], json.dumps(list(dict.fromkeys(entry_ids))[:12]), now, now, " ".join(request.split())[:300], int(auto_render)),
        )
    return get_episode(connection, episode_id)


def get_episode(connection: sqlite3.Connection, episode_id: str) -> Episode:
    row = connection.execute(
        "SELECT e.*, l.listened_at FROM podcast_episodes e LEFT JOIN podcast_listens l ON l.episode_id = e.id WHERE e.id = ?",
        (episode_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError("podcast episode", episode_id)
    return _episode(row)


def list_episodes(connection: sqlite3.Connection, *, limit: int = 50) -> list[Episode]:
    rows = connection.execute(
        "SELECT e.*, l.listened_at FROM podcast_episodes e LEFT JOIN podcast_listens l ON l.episode_id = e.id"
        " ORDER BY e.created_at DESC, e.id LIMIT ?",
        (max(1, int(limit)),),
    ).fetchall()
    return [_episode(row) for row in rows]


def set_sources(connection: sqlite3.Connection, episode_id: str, sources: list[dict[str, str]]) -> None:
    with transaction(connection) as tx:
        tx.execute("UPDATE podcast_episodes SET sources = ? WHERE id = ?", (json.dumps(sources[:40]), episode_id))


def set_script(connection: sqlite3.Connection, episode_id: str, *, title: str, script: list[dict[str, str]], takeaways: list[str]) -> Episode:
    lines = [
        {"speaker": line["speaker"] if line.get("speaker") in SPEAKERS else "A", "text": " ".join(str(line.get("text") or "").split())[:MAX_LINE_CHARS]}
        for line in script[:MAX_LINES]
        if str(line.get("text") or "").strip()
    ]
    now = utc_now()
    with transaction(connection) as tx:
        tx.execute(
            "UPDATE podcast_episodes SET title = ?, status = 'scripted', status_detail = '', script = ?, takeaways = ?,"
            " audio_name = '', audio_bytes = 0, duration_seconds = 0, updated_at = ? WHERE id = ?",
            (title[:120] or "Untitled episode", json.dumps(lines), json.dumps([t[:200] for t in takeaways[:5]]), now, episode_id),
        )
    return get_episode(connection, episode_id)


def set_rendered(connection: sqlite3.Connection, episode_id: str, *, audio_name: str, audio_bytes: int, duration_seconds: int, voices: dict[str, str]) -> Episode:
    now = utc_now()
    with transaction(connection) as tx:
        tx.execute(
            "UPDATE podcast_episodes SET status = 'rendered', status_detail = '', audio_name = ?, audio_bytes = ?, duration_seconds = ?, voices = ?, updated_at = ? WHERE id = ?",
            (audio_name, int(audio_bytes), int(duration_seconds), json.dumps(voices), now, episode_id),
        )
    return get_episode(connection, episode_id)


def set_failed(connection: sqlite3.Connection, episode_id: str, detail: str, *, keep_script: bool = True) -> Episode:
    now = utc_now()
    with transaction(connection) as tx:
        tx.execute(
            "UPDATE podcast_episodes SET status = ?, status_detail = ?, updated_at = ? WHERE id = ?",
            ("scripted" if keep_script and get_episode(connection, episode_id).script else "failed", detail[:500], now, episode_id),
        )
    return get_episode(connection, episode_id)


def set_listened(connection: sqlite3.Connection, episode_id: str, listened: bool) -> Episode:
    """Finished: to the archive. Not finished after all: back to the list."""
    get_episode(connection, episode_id)
    with transaction(connection) as tx:
        if listened:
            tx.execute(
                "INSERT INTO podcast_listens (episode_id, listened_at) VALUES (?, ?) ON CONFLICT(episode_id) DO NOTHING",
                (episode_id, utc_now()),
            )
        else:
            tx.execute("DELETE FROM podcast_listens WHERE episode_id = ?", (episode_id,))
    return get_episode(connection, episode_id)


# At most this many episodes waiting to be heard (ADR 0027), on the Mac and in
# the cloud copy alike; an episode listened to gives its audio up everywhere.
MAX_HOSTED = 10
CLOUD_KEEP = MAX_HOSTED
AUDIO_NAME = re.compile(r"\Apod_[A-Za-z0-9]{1,60}\.m4a\Z")


def podcasts_dir(source_dir: Path) -> Path:
    return source_dir.parent / "podcasts"


def waiting(connection: sqlite3.Connection) -> list[Episode]:
    """Episodes not yet heard and not failed: what counts against the ten."""
    return [e for e in list_episodes(connection, limit=500) if e.listened_at is None and e.status != "failed"]


# --- progress, as a small file beside the audio, so a render in another process can report it


def _progress_path(directory: Path, episode_id: str) -> Path:
    return directory / f".progress-{episode_id}.json"


def set_progress(directory: Path, episode_id: str, stage: str, done: int = 0, total: int = 0) -> None:
    import time

    directory.mkdir(parents=True, exist_ok=True)
    path = _progress_path(directory, episode_id)
    started = time.time()
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
        if previous.get("stage") == stage:
            started = float(previous.get("started", started))
    except (OSError, ValueError):
        pass
    partial = path.with_suffix(".partial")
    partial.write_text(json.dumps({"stage": stage, "done": done, "total": total, "started": started}), encoding="utf-8")
    partial.replace(path)


def clear_progress(directory: Path, episode_id: str) -> None:
    _progress_path(directory, episode_id).unlink(missing_ok=True)


WRITING_SHARE = 30  # percent of the bar for writing the script; voicing has the rest
WRITING_TYPICAL_SECONDS = 120.0


def progress(directory: Path, episode_id: str) -> dict[str, Any] | None:
    """Where an episode in the works has got to: a stage, a percent and a label."""
    import time

    try:
        data = json.loads(_progress_path(directory, episode_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    stage = str(data.get("stage") or "")
    done, total = int(data.get("done") or 0), int(data.get("total") or 0)
    if stage == "writing":
        elapsed = max(0.0, time.time() - float(data.get("started") or time.time()))
        # The model gives no progress of its own: an estimate that slows as it nears its share.
        percent = WRITING_SHARE * (1 - 0.5 ** (elapsed / (WRITING_TYPICAL_SECONDS / 2)))
        return {"stage": stage, "percent": round(percent), "label": "Writing the script"}
    if stage == "queued":
        return {"stage": stage, "percent": WRITING_SHARE, "label": "Waiting for the episode before it to finish voicing"}
    if stage == "rendering":
        share = (done / total) if total else 0.0
        return {
            "stage": stage,
            "percent": round(WRITING_SHARE + (100 - WRITING_SHARE) * share),
            "label": f"Voicing line {min(done + 1, total)} of {total}" if total and done < total else "Encoding the audio",
        }
    return None


DRAFT_SETTLE_SECONDS = 90


def drafts_to_write(connection: sqlite3.Connection, directory: Path) -> list[Episode]:
    """Episodes asked for where there is no model (the phone's copy), arrived here unwritten
    (feedback of 15 October): oldest first. One this Mac is writing now has a progress file
    and is left to it; one just created here gets a moment to start."""
    from datetime import datetime, timedelta, timezone

    settled = (datetime.now(timezone.utc) - timedelta(seconds=DRAFT_SETTLE_SECONDS)).strftime("%Y-%m-%dT%H:%M:%S")
    drafts = [
        e for e in list_episodes(connection, limit=500)
        if e.status == "draft" and not e.script and e.listened_at is None and e.created_at[:19] < settled and progress(directory, e.id) is None
    ]
    return sorted(drafts, key=lambda e: e.created_at)


def unheard_without_audio(connection: sqlite3.Connection, *, limit: int = MAX_HOSTED) -> list[Episode]:
    """Written, not yet listened to, and with no audio: the episodes still to voice, newest first."""
    return [
        e for e in list_episodes(connection, limit=500) if e.status == "scripted" and e.script and not e.audio_name and e.listened_at is None
    ][:limit]


def unheard_with_audio(connection: sqlite3.Connection) -> list[Episode]:
    """Rendered and not yet listened to, newest first."""
    return [e for e in list_episodes(connection, limit=500) if e.audio_name and e.listened_at is None]


def retire_audio(connection: sqlite3.Connection, directory: Path, *, role: str, keep: int = CLOUD_KEEP) -> list[str]:
    """Delete the audio of every episode listened to (ADR 0027). The cloud copy
    also keeps only the `keep` newest unheard ones. On the Mac, which owns the
    episodes, a retired episode goes back to its script; it can be rendered again.
    The script, take-homes and sources stay. Returns the names removed."""
    removed: list[str] = []
    episodes = list_episodes(connection, limit=500)
    kept_unheard = 0
    for episode in episodes:  # newest first
        if not episode.audio_name:
            continue
        retire = episode.listened_at is not None
        if not retire and role == "foris":
            kept_unheard += 1
            retire = kept_unheard > keep
        if not retire:
            continue
        path = directory / episode.audio_name
        if path.is_file():
            path.unlink(missing_ok=True)
            removed.append(episode.audio_name)
        if role != "foris" and episode.listened_at is not None:
            with transaction(connection) as tx:
                tx.execute(
                    "UPDATE podcast_episodes SET status = 'scripted', audio_name = '', audio_bytes = 0, duration_seconds = 0, updated_at = ? WHERE id = ?",
                    (utc_now(), episode.id),
                )
    return removed


def delete_episode(connection: sqlite3.Connection, episode_id: str) -> str:
    """Remove the row; returns the audio name so the caller can remove the file."""
    episode = get_episode(connection, episode_id)
    with transaction(connection) as tx:
        tx.execute("DELETE FROM podcast_episodes WHERE id = ?", (episode_id,))
    return episode.audio_name
