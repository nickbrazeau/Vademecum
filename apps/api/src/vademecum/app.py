"""FastAPI application factory.

Boundaries kept apart on purpose: this module wires HTTP to storage, to the
Codex App Server bridge and to the literature watcher, and owns no SQL, no
product rules and no protocol knowledge of its own.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request
from starlette.responses import Response

from . import __version__
from .api import errors, origin
from .api import (
    routes_cases,
    routes_encyclopedia,
    routes_flashcards,
    routes_flags,
    routes_podcasts,
    routes_socratic,
    routes_health,
    routes_literature,
    routes_maintenance,
    routes_media,
    routes_model,
    routes_overview,
    routes_piles,
    routes_reports,
    routes_schedule,
    routes_sources,
    routes_sync,
    routes_tutor,
    routes_workspace,
    routes_notes,
    routes_learning,
)
from .appserver import ModelBridge
from .appserver.transport import Transport
from .appserver.turns import TurnRunner
from .config import DATABASE_FILENAME, Settings, find_repo_root, get_settings, settings_file_path
from .db import COMMON_DATABASE_FILENAME, connect, connect_reader, prepare_common_database
from .ingest import folder as folder_intake
from .literature import ALLOWED_HOSTS, HttpsFetcher, LiteratureWatcher, PubMedProvider
from .literature.pubmed import HOST as PUBMED_HOST
from .logging_setup import log_requests
from .model import BuildService
from .model.host import HostTurns
from .model.narrator import Narrator
from .storage import learning, literature as literature_store, membership
from .tenancy import (
    OWNER_ID,
    SharedStoreResolver,
    TokenResolver,
    Workspace,
    Workspaces,
    prepare_workspace_database,
)

logger = logging.getLogger("vademecum")

API_PREFIX = "/api"

DESCRIPTION = (
    "Local-first clinical-learning workspace, bound to loopback. Your material is stored "
    "on Source. Two explicit actions transmit content, each after showing exactly what "
    "would be sent: Build learning material sends the source excerpts you previewed, and "
    "Grade sends one question, its reference answer and your typed answer. Both go to "
    "OpenAI through the local Codex process using ChatGPT sign-in; no API key is used. "
    "The literature watch sends short public topic words to PubMed and no learning content."
)


def static_root() -> Path | None:
    """The built frontend, when there is one. Absent in development."""
    repo_root = find_repo_root()
    if repo_root is None:
        return None
    candidate = repo_root / "apps" / "web" / "dist"
    return candidate if (candidate / "index.html").exists() else None


def prepare_database(settings: Settings) -> tuple[Path, Path]:
    """Prepare the single-owner data directory and bring its schema up to date.

    The owner's workspace is the data directory itself. Per-learner workspaces
    go through ``tenancy.Workspaces``, which calls the same preparation.
    """
    data_dir = settings.prepare()
    database_path = data_dir / DATABASE_FILENAME
    prepare_workspace_database(database_path, settings)
    prepare_common_database(data_dir / COMMON_DATABASE_FILENAME)
    return database_path, data_dir


def build_fetcher(settings: Settings) -> HttpsFetcher | None:
    """The one HTTPS client to the one allowlisted host, or None when off.

    One per process, shared by every workspace's provider: the throttle is
    the fetcher's, and NCBI's limit is per caller, not per learner.
    """
    if not settings.literature_enabled:
        return None
    host = PUBMED_HOST
    assert host in ALLOWED_HOSTS
    return HttpsFetcher(
        host,
        timeout=settings.literature_request_timeout,
        contact_email=settings.literature_contact_email,
        ncbi_key=settings.literature_ncbi_key,
    )


def build_provider(settings: Settings, fetcher: HttpsFetcher | None = None) -> PubMedProvider | None:
    """The literature provider, or None when the watch is switched off."""
    if not settings.literature_enabled:
        return None
    shared = fetcher or build_fetcher(settings)
    assert shared is not None
    return PubMedProvider(shared, max_results=settings.literature_max_results)


def current_sources_dir(settings: Settings) -> Path | None:
    """The source folder as of now, not as of startup.

    `setup folder` records a new location in the settings file while the API
    may well be running; every scan re-reads the file so the change takes
    effect without a restart. Without a settings file, the settings this
    process was built with stand.
    """
    path = settings_file_path()
    if path.is_file():
        fresh = Settings(_env_file=str(path), _env_file_encoding="utf-8")  # type: ignore[call-arg]
        fresh = fresh.model_copy(update={"tenancy": settings.tenancy, "model_provider": settings.model_provider})
        return fresh.resolve_sources_dir()
    return settings.resolve_sources_dir()


def backfill_pictures(database_path: Path, source_dir: Path) -> dict:
    """Pictures for sources stored before they were kept (ADR 0013), and again for any
    that reached the old cap of 200 (feedback of 5 October); own connection."""
    from .ingest.backfill import backfill_pictures as run
    from .ingest.backfill import regather_capped_images

    connection = connect(database_path)
    try:
        result = run(connection, source_dir=source_dir)
        result["regathered"] = regather_capped_images(connection, source_dir=source_dir)
        return result
    finally:
        connection.close()


def pictures_waiting(database_path: Path) -> bool:
    """Cheap: is there any picture work to do at all?"""
    from .ingest.backfill import REGATHERED_KEY
    from .ingest.images import MAX_PER_DOCUMENT, OLD_MAX_PER_DOCUMENT

    connection = connect(database_path)
    try:
        if connection.execute("SELECT 1 FROM sources WHERE images_at IS NULL LIMIT 1").fetchone():
            return True
        done = connection.execute("SELECT value FROM app_state WHERE key = ?", (REGATHERED_KEY,)).fetchone()
        if done is not None and done["value"] == str(MAX_PER_DOCUMENT):
            return False
        return connection.execute(
            "SELECT 1 FROM source_images GROUP BY source_id HAVING COUNT(*) >= ? LIMIT 1", (OLD_MAX_PER_DOCUMENT,)
        ).fetchone() is not None
    finally:
        connection.close()


async def _pictures_in_background(database_path: Path, source_dir: Path) -> dict:
    """Reading pictures from a long PDF is heavy, pure-Python work: in a process of its
    own, so the web app keeps answering; only started when there is work."""
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor

    if not await asyncio.to_thread(pictures_waiting, database_path):
        return {}
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        return await asyncio.get_running_loop().run_in_executor(pool, backfill_pictures, database_path, source_dir)


def scan_sources_folder(database_path: Path, source_dir: Path, folder: Path | None, max_new: int | None = None) -> dict:
    """One scan of the learner's folder, on its own connection (ADR 0012)."""
    if folder is None:
        return {"folder_present": False, "stored": [], "piles_created": [], "rejected": []}
    folder.mkdir(parents=True, exist_ok=True)
    folder_intake.scaffold(folder)
    # What each file was at the last scan (size, modified time, contents' digest), kept on
    # this Mac beside the records and never synced, so unchanged files are not read again.
    cache_path = source_dir.parent.parent / "scan-cache.json"
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(cache, dict):
            cache = {}
    except (OSError, ValueError):
        cache = {}
    before = len(cache)
    connection = connect(database_path)
    try:
        report = folder_intake.scan_folder(connection, source_dir=source_dir, folder=folder, max_new=max_new, cache=cache)
    finally:
        connection.close()
    if len(cache) != before or report.get("stored"):
        try:
            partial = cache_path.with_suffix(".partial")
            partial.write_text(json.dumps(cache), encoding="utf-8")
            partial.replace(cache_path)
        except OSError:
            pass
    if report["stored"] or report["piles_created"]:
        # Counts only. Filenames and pile names are the learner's words.
        logger.info(
            "folder_scan stored=%d piles_created=%d rejected=%d",
            len(report["stored"]),
            len(report["piles_created"]),
            len(report["rejected"]),
        )
    return report


SCAN_BATCH = 8


def _record_scan(database_path: Path, report: dict) -> None:
    from .storage import construction

    connection = connect(database_path)
    try:
        construction.record_scan(connection, report)
    finally:
        connection.close()


async def _scan_elsewhere(app: FastAPI, database_path: Path, source_dir: Path, folder: Path | None) -> dict:
    """A scan in a process of its own: reading a long PDF is pure Python, and in
    a thread it holds the interpreter lock long enough to starve every request.
    Falls back to a thread if the process cannot be had."""
    from concurrent.futures import ProcessPoolExecutor
    from concurrent.futures.process import BrokenProcessPool
    import multiprocessing

    pool = getattr(app.state, "scan_pool", None)
    if pool is None:
        try:
            pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
        except (OSError, ValueError):
            pool = False
        app.state.scan_pool = pool
    if pool:
        try:
            return await asyncio.get_running_loop().run_in_executor(pool, scan_sources_folder, database_path, source_dir, folder, SCAN_BATCH)
        except BrokenProcessPool:
            app.state.scan_pool = None
    return await asyncio.to_thread(scan_sources_folder, database_path, source_dir, folder, SCAN_BATCH)


async def _watch_folder(app: FastAPI, database_path: Path, source_dir: Path, interval: float) -> None:
    """Scan the folder now and every `interval` seconds; a failed scan is reported, not fatal.

    The folder is re-resolved each time, so a `setup folder` while this runs
    is honoured at the next scan and `app.state.sources_folder` follows it.
    A folder with more new files than one scan takes is scanned again at once.
    """
    first = True
    more = False
    while True:
        if not first and not more:
            await asyncio.sleep(interval)
        first = False
        try:
            folder = current_sources_dir(app.state.settings)
            app.state.sources_folder = folder
            app.state.scanning = True
            try:
                report = await _scan_elsewhere(app, database_path, source_dir, folder)
            finally:
                app.state.scanning = False
            more = bool(report.get("more_waiting"))
            # Recorded for Construction, which shows what is waiting and what was turned away.
            if report.get("stored") or report.get("rejected") or report.get("more_waiting"):
                await asyncio.to_thread(_record_scan, database_path, report)
            # Encyclopedia pages as Markdown files beside the piles, both ways (ADR 0026).
            await asyncio.to_thread(sync_page_files, database_path, folder, source_dir)
            if report.get("stored") or report.get("piles_created"):
                # Something new in a pile: the dissection agent, if it is
                # watching, builds it now rather than at its next look.
                dissector = getattr(app.state, "dissector", None)
                if dissector is not None:
                    dissector.kick()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the watch reports and continues
            more = False
            logger.error("folder_scan_failed error=%s", type(exc).__name__)


def sync_page_files(database_path: Path, folder: Path | None, source_dir: Path | None = None) -> dict:
    from .storage import figures, page_files

    connection = connect(database_path)
    try:
        # Figures from the owner's own pictures, placed by provenance, before the files go out.
        figures.refresh(connection)
        result = page_files.sync_folder(connection, folder, None if source_dir is None else source_dir.parent / "images")
        # The owner's notes, mirrored the same way (ADR 0032).
        from .storage import note_files

        result["notes"] = note_files.sync_folder(connection, folder)
        return result
    except Exception as exc:  # noqa: BLE001 - a file the owner left half-written is no reason to stop the watch
        logger.error("page_files_failed error=%s", type(exc).__name__)
        return {"written": 0, "read": 0}
    finally:
        connection.close()


async def _watch_parent(parent_pid: int, interval: float = 2.0) -> None:
    """Stop this process when the one that started it is gone (ADR 0012).

    The MCP server starts the API as a child and stops it on exit, but an
    assistant that kills the server outright gives it no chance to. The child
    notices its parent has changed (to launchd, on macOS) and asks itself to
    shut down the way a Ctrl-C would, so the next server start finds the port
    free and starts current code.
    """
    import os
    import signal

    while True:
        await asyncio.sleep(interval)
        if os.getppid() != parent_pid:
            logger.info("parent_gone pid=%d; stopping", parent_pid)
            signal.raise_signal(signal.SIGTERM)
            return


def sync_with_peer(database_path: Path, source_dir: Path, settings: Settings) -> dict:
    """One sync round with the configured peer, on its own connection (ADR 0015)."""
    from .sync import HttpTransport, Peer, sync_once

    from .storage import podcasts
    from .sync import push_podcast_audio

    peer = Peer(HttpTransport(settings.sync_peer_url), settings.resolved_sync_token())
    connection = connect(database_path)
    try:
        from .storage import page_changes

        # Page edits and deletions made on the cloud copy are applied to the Mac's own pages
        # as soon as they arrive, so the result goes back in the same round (feedback of 10 October).
        folder = current_sources_dir(settings)
        result = sync_once(
            connection, peer=peer, source_dir=source_dir, role=settings.sync_role_name, scope=settings.sync_scope,
            after_pull=lambda conn: page_changes.apply_waiting(conn, folder),
        )
        # Listened to on the phone: retired here too. Then the newest unheard
        # episodes' audio goes to the cloud copy, so the phone plays them (ADR 0027).
        podcasts.retire_audio(connection, podcasts.podcasts_dir(source_dir), role=settings.sync_role_name)
        result["podcast_audio_sent"] = push_podcast_audio(connection, peer, source_dir)
        from .sync import push_figures

        result["figures_sent"] = push_figures(connection, peer, source_dir)
        return result
    finally:
        connection.close()


async def _remember_model(app: FastAPI | None, database_path: Path, settings: Settings) -> None:
    """The Mac's connection, noted before each sync so the phone's copy can show it."""
    bridge = getattr(getattr(app, "state", None), "model_bridge", None) if app is not None else None
    if bridge is None or settings.model_provider not in ("codex", "claude"):
        return
    try:
        value = await asyncio.wait_for(bridge.status(), timeout=30)
    except Exception:  # noqa: BLE001 - a courtesy, never a reason to skip the sync
        return

    def write() -> None:
        from .storage import model_seen

        connection = connect(database_path)
        try:
            model_seen.record(connection, settings.model_provider, value)
        finally:
            connection.close()

    try:
        await asyncio.to_thread(write)
    except Exception:  # noqa: BLE001
        pass


async def _relay_loop(database_path: Path, settings: Settings, turn_factory: Any) -> None:
    """The Mac's side of the Socratic relay. Idle, it checks the Worker's flag every
    few seconds, which does not wake the phone's copy. When the owner has the tutor
    open on the phone, it collects turns from the phone's copy, answers each on this
    Mac's own connection with the page it holds, and posts the reply back; after ten
    quiet minutes it goes back to checking the flag."""
    import time

    from .model import relay as relay_rules
    from .model import socratic as tutor
    from .sync import HttpTransport, Peer

    peer = Peer(HttpTransport(settings.sync_peer_url, timeout=40), settings.resolved_sync_token())
    active_until = 0.0
    refills: list[asyncio.Task] = []
    while True:
        try:
            if time.monotonic() >= active_until:
                wanted = await asyncio.to_thread(peer.relay_wanted)
                if wanted is None or time.time() - wanted > relay_rules.WANTED_FRESH_SECONDS:
                    await asyncio.sleep(4)
                    continue
                if active_until == 0.0 or time.monotonic() >= active_until:
                    logger.info("relay_active")
                active_until = time.monotonic() + relay_rules.IDLE_SECONDS_FREE
            requests = await asyncio.to_thread(peer.relay_wait, 20)
            for asked in requests:
                active_until = time.monotonic() + relay_rules.IDLE_SECONDS_FREE
                payload = await tutor.compute_turn(
                    database_path,
                    scope_id=str(asked.get("session_id")),
                    entry_id=asked.get("entry_id"),
                    transcript=[(str(t.get("role")), str(t.get("text"))) for t in asked.get("transcript") or []],
                    exchanges=int(asked.get("exchanges") or 0),
                    turn_factory=turn_factory,
                    focus=str(asked.get("focus") or ""),
                    finish=bool(asked.get("finish")),
                    kind=str(asked.get("kind") or "case"),
                )
                await asyncio.to_thread(peer.relay_reply, str(asked.get("id")), payload)
                logger.info("relay_answered")
                if payload.get("done") or asked.get("finish"):
                    # A session ended on the phone: more topics ready for the next one.
                    # In the background, so the phone's next turn is not held up.
                    refills = [t for t in refills if not t.done()] + [asyncio.create_task(tutor.refill_openings(database_path, turn_factory))]
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the relay retries; the tutor waits
            logger.info("relay_retry error=%s", type(exc).__name__)
            await asyncio.sleep(10)


async def _voice_waiting(
    app: FastAPI, database_path: Path, source_dir: Path, *, interval: float = 600.0, drafts_every: float = 60.0, workspace: Any = None
) -> None:
    """Give every written, unheard episode its audio on this Mac (feedback of 9 October),
    one at a time and behind the same lock as a render asked for in the app, so the phone
    always has a real recording to play rather than the browser's own voice. An episode
    asked for on the phone arrives here as a draft (feedback of 15 October): it is written
    within a minute or so, then voiced."""
    from .model import kokoro
    from .model import podcasts as service
    from .storage import podcasts as store

    voices = kokoro.voices_dir_for(source_dir.parent.parent)
    await asyncio.sleep(60)
    since_voicing = interval
    while True:
        wrote = False
        try:
            connection = connect(database_path)
            try:
                drafts = store.drafts_to_write(connection, store.podcasts_dir(source_dir))
            finally:
                connection.close()
            for episode in drafts:
                factory = getattr(workspace, "turn_factory", None)
                if factory is None:
                    break
                result = await service.write_script(database_path, episode.id, factory)
                wrote = True
                logger.info("podcast_written_for_phone ok=%s", result.get("status") == "scripted")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the loop reports and continues
            logger.error("podcast_writing_failed error=%s", type(exc).__name__)
        if not wrote and since_voicing < interval:
            await asyncio.sleep(drafts_every)
            since_voicing += drafts_every
            continue
        since_voicing = 0.0
        try:
            if service.available_voices(voices):
                connection = connect(database_path)
                try:
                    waiting = store.unheard_without_audio(connection)
                finally:
                    connection.close()
                for episode in waiting:
                    lock = getattr(app.state, "podcast_render_lock", None)
                    if lock is None:
                        lock = app.state.podcast_render_lock = asyncio.Lock()
                    async with lock:
                        result = await service.render(
                            database_path, episode.id, store.podcasts_dir(source_dir), service.default_voices(voices),
                            synth=getattr(app.state, "podcast_synth", None),
                            encode=getattr(app.state, "podcast_encode", None) or service.afconvert_encode,
                            voices_dir=voices,
                        )
                    logger.info("podcast_voiced ok=%s", "error" not in result)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the loop reports and continues
            logger.error("podcast_voicing_failed error=%s", type(exc).__name__)
        await asyncio.sleep(drafts_every)
        since_voicing += drafts_every


async def _sync_loop(database_path: Path, source_dir: Path, settings: Settings, app: FastAPI | None = None) -> None:
    """Sync every `sync_interval` seconds; a failed round is logged, not fatal."""
    while True:
        await asyncio.sleep(settings.sync_interval)
        await _remember_model(app, database_path, settings)
        try:
            result = await asyncio.to_thread(sync_with_peer, database_path, source_dir, settings)
            # A source added on the phone arrived (feedback of 6 October): the encyclopedia
            # agent builds from it now rather than at its next look.
            dissector = getattr(getattr(app, "state", None), "dissector", None) if app is not None else None
            if dissector is not None and int((result or {}).get("applied") or 0) > 0:
                dissector.kick()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the loop reports and continues
            # A SyncError says only what the peer answered and to which route; it carries no content.
            detail = str(exc)[:160] if type(exc).__name__ == "SyncError" else ""
            logger.error("sync_failed error=%s detail=%s", type(exc).__name__, detail)


def _status_change_handler(database_path: Path):
    """Hold dependent material when a watched paper is retracted or corrected.

    The watcher discovers the change; the learning bank has to react to it, or a
    question whose only evidence has been retracted keeps being asked. A
    correction is not a retraction -- both hold, neither auto-releases, and only
    a fresh verification pass can put a question back.
    """

    def handle(changes: list[dict[str, object]]) -> None:
        if not changes:
            return
        connection = connect(database_path)
        try:
            for change in changes:
                record_id = str(change.get("record_id") or "")
                if not record_id:
                    continue
                newly = str(change.get("newly") or "")
                reason = {
                    "retracted": (
                        "A paper this point was linked to has been retracted. It "
                        "is held until you re-check it."
                    ),
                    "corrected": (
                        "A paper this point was linked to has been corrected. "
                        "That is not a retraction, but it is held until you "
                        "re-check it."
                    ),
                }.get(
                    newly,
                    "A paper this point was linked to has changed status. It is "
                    "held until you re-check it.",
                )
                learning.flag_points_for_record(connection, record_id, reason=reason)
        except Exception:
            # The watcher must not die because the bank could not be updated.
            logger.exception("status_change_handler_failed")
        finally:
            connection.close()

    return handle


def _stack_dumps_on_signal() -> None:
    """`kill -USR1 <pid>` writes every thread's stack to the log: a busy server can be
    diagnosed without stopping it. Python stacks only; no data."""
    import faulthandler
    import signal
    import sys

    try:
        faulthandler.register(signal.SIGUSR1, file=sys.stderr, all_threads=True)
    except (AttributeError, ValueError, RuntimeError):
        pass


def create_app(
    settings: Settings | None = None,
    *,
    transport_factory: Callable[[], Transport] | None = None,
    provider_factory: Callable[[], object | None] | None = None,
    token_resolver: TokenResolver | None = None,
    narrator: Narrator | None = None,
) -> FastAPI:
    """Build the application.

    ``transport_factory``, ``provider_factory``, ``token_resolver`` and
    ``narrator`` are the seams the test suite uses: a scripted transport
    substitutes for the managed ``codex app-server`` child, a fake provider
    substitutes for PubMed, a static resolver substitutes for the MCP server's
    access store, and a stand-in voice for the speech model, so the whole stack
    runs with no socket and no model call anywhere.
    """
    _stack_dumps_on_signal()
    resolved = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        root = resolved.prepare()
        app.state.settings = resolved
        app.state.model_mode = resolved.model_provider
        app.state.common_database_path = root / COMMON_DATABASE_FILENAME
        prepare_common_database(app.state.common_database_path)
        # Multi tenancy: who a token belongs to. The production resolver reads
        # the MCP server's access store beside this data directory (ADR 0010);
        # the path is the MCP server's convention, pinned by a test over there.
        app.state.token_resolver = token_resolver or SharedStoreResolver(
            root / "mcp" / "access.sqlite3"
        )

        # The owner's Codex bridge. Constructed, not started: nothing spawns
        # until a request needs it, and in multi tenancy no request may.
        if resolved.pilot_enabled:
            app.state.model_bridge = None
        elif resolved.model_provider == "claude":
            # Claude through the Claude Code CLI (ADR 0019): the same shape,
            # signed in by the owner in a terminal, started per turn.
            from .model.claude_cli import ClaudeCliBridge

            app.state.model_bridge = ClaudeCliBridge(
                resolved.resolve_claude_path(),
                working_directory=root,
                request_timeout=resolved.appserver_request_timeout,
            )
        else:
            app.state.model_bridge = ModelBridge(
                codex_path=resolved.resolve_codex_path(),
                working_directory=root,
                client_version=__version__,
                request_timeout=resolved.appserver_request_timeout,
                startup_timeout=resolved.appserver_startup_timeout,
                transport_factory=transport_factory,
            )
        # One PubMed client for the whole process (ADR 0010): every workspace's
        # provider shares its throttle, so the process as a whole stays inside
        # NCBI's allowance however many learners are checking.
        app.state.literature_fetcher = None if provider_factory else build_fetcher(resolved)
        make_provider = provider_factory or (
            lambda: build_provider(resolved, app.state.literature_fetcher)
        )

        def personal_services(workspace: Workspace, workspace_provider) -> None:
            """Compatibility builds and model turns are absent from the hosted pilot."""
            from .storage import knowledge as knowledge_store

            with closing(connect(app.state.common_database_path)) as common:
                knowledge_store.ensure_site_and_resident(
                    common, site_id=resolved.site_id, site_name=resolved.site_name,
                    resident_id=workspace.learner_id,
                )
            # Who does the model work (ADR 0009). In host mode this process has
            # no turn runner at all: the pipeline files pending turns for the
            # learner's ChatGPT.
            if resolved.model_provider == "host":
                host_turns: HostTurns | None = HostTurns(
                    workspace.database_path, ttl_seconds=resolved.host_turn_ttl
                )
                abandoned = host_turns.sweep()
                if abandoned:
                    logger.info("pending_turns_abandoned count=%d", abandoned)
                pipeline_turns: object = host_turns
            elif resolved.model_provider == "claude":
                host_turns = None
                from .model.claude_cli import ClaudeCliRunner

                def claude_turn_factory() -> ClaudeCliRunner:
                    return ClaudeCliRunner(
                        resolved.resolve_claude_path(),
                        workspace=workspace.model_workspace,
                        turn_timeout=resolved.appserver_turn_timeout,
                    )

                pipeline_turns = claude_turn_factory
            else:
                host_turns = None

                def codex_turn_factory() -> TurnRunner:
                    # A turn's cwd is the isolated empty workspace directory,
                    # which is what keeps project instructions and the owner's
                    # files out of a grading thread.
                    return TurnRunner(
                        app.state.model_bridge.client,
                        workspace=workspace.model_workspace,
                        turn_timeout=resolved.appserver_turn_timeout,
                    )

                pipeline_turns = codex_turn_factory
            workspace.host_turns = host_turns
            workspace.turn_factory = pipeline_turns
            workspace.build_service = BuildService(
                database_path=workspace.database_path,
                turn_factory=pipeline_turns,
                provider_factory=workspace_provider,
            )

        async def open_services(workspace: Workspace) -> None:
            """Opt-in literature checks run only during an active enrollment."""
            def enrolled() -> bool:
                if workspace.closed:
                    return False
                with closing(connect_reader(app.state.common_database_path, existing=True)) as db:
                    member = membership.active(db, workspace.learner_id)
                    return member is not None and member.role == "resident"

            def workspace_provider():
                """The provider, told where this workspace's preferences live."""
                provider = make_provider()
                if provider is not None and hasattr(provider, "preference_reader"):
                    def read_preferences() -> dict:
                        reader = connect(workspace.database_path)
                        try:
                            return literature_store.get_settings(reader)
                        finally:
                            reader.close()

                    provider.preference_reader = read_preferences
                return provider

            if not resolved.pilot_enabled:
                personal_services(workspace, workspace_provider)
            workspace.provider_factory = workspace_provider  # type: ignore[attr-defined]
            watcher: LiteratureWatcher | None = None
            if resolved.literature_enabled:
                connection = connect(workspace.database_path)
                try:
                    preferences = literature_store.get_settings(connection)
                finally:
                    connection.close()
                watcher = LiteratureWatcher(
                    database_path=workspace.database_path,
                    provider=workspace_provider(),
                    interval_hours=preferences.get(
                        "interval_hours", resolved.literature_interval_hours
                    ),
                    # Opt-in: the periodic sweep runs only if the learner
                    # switched it on. A manual "Check now" works regardless.
                    enabled=bool(preferences.get("weekly_enabled")),
                    on_status_change=None if resolved.pilot_enabled else _status_change_handler(workspace.database_path),
                    access_active=enrolled if resolved.pilot_enabled else None,
                )
                await watcher.start()
            workspace.watcher = watcher

        app.state.workspaces = Workspaces(resolved, open_services=open_services)
        # Reads the podcast in each gap bundle aloud on this machine (ADR 0046).
        app.state.narrator = narrator or Narrator(resolved.resolve_voices_dir()) if resolved.pilot_enabled else None

        def refusing_turn_factory() -> TurnRunner:
            raise RuntimeError("this process does not run model turns")

        app.state.turn_factory = refusing_turn_factory
        app.state.sources_folder = None
        folder_task: asyncio.Task[None] | None = None
        backfill_task: asyncio.Task[dict] | None = None
        parent_task: asyncio.Task[None] | None = None
        if resolved.parent_pid is not None:
            parent_task = asyncio.create_task(_watch_parent(resolved.parent_pid))
        sync_task: asyncio.Task[None] | None = None
        if resolved.tenancy == "single":
            # The owner's workspace, opened at startup so migrations run before
            # the first request, as they always have. The handles below are
            # what the single-owner deployment and its tests reach for.
            owner = await app.state.workspaces.get(OWNER_ID)
            app.state.database_path = owner.database_path
            app.state.data_dir = owner.data_dir
            app.state.source_dir = owner.source_dir
            app.state.build_service = owner.build_service
            # Builds on a timer (ADR 0018): the owner's own Mac working through
            # the piles; refuses to run in host mode and says why.
            from .model.schedule import BuildScheduler

            from .model.flags_filing import filer_for
            from .model.reports import parser_for

            read_reports = parser_for(owner.database_path, owner.turn_factory)
            file_flags = filer_for(owner.database_path, owner.turn_factory)

            async def before_builds() -> int:
                """Exam reports read, then unfiled flags filed (ADR 0020, 0021)."""
                count = int(await read_reports() or 0)
                await file_flags()
                return count

            # The encyclopedia (ADR 0023): compiled from what the builds made,
            # after them, on "Compile now", and by the dissection agent; one
            # compile at a time, whoever asks; needs the Mac's own connection.
            from .model import encyclopedia as encyclopedia_service
            from .model.dissection import Dissector

            app.state.encyclopedia_lock = asyncio.Lock()
            owner_provider_factory = getattr(owner, "provider_factory", None)

            async def refresh_encyclopedia(*, reason: str = "scheduled") -> dict:
                async with app.state.encyclopedia_lock:
                    provider = owner_provider_factory() if owner_provider_factory is not None else None
                    return await encyclopedia_service.refresh(
                        owner.database_path, owner.turn_factory, reason=reason, provider=provider
                    )

            unattended = resolved.model_provider in ("codex", "claude")
            app.state.encyclopedia_runner = refresh_encyclopedia if unattended else None
            app.state.encyclopedia_task = None
            app.state.dissector = Dissector(
                database_path=owner.database_path,
                service=owner.build_service,
                refresh=refresh_encyclopedia if unattended else None,
                model_mode=resolved.model_provider,
            )
            app.state.dissector.resume()

            def encyclopedia_review_due() -> bool:
                from .model import review as encyclopedia_review

                connection = connect(owner.database_path)
                try:
                    return encyclopedia_review.due(connection)
                finally:
                    connection.close()

            app.state.build_scheduler = BuildScheduler(
                database_path=owner.database_path,
                service=owner.build_service,
                model_mode=resolved.model_provider,
                before=before_builds,
                after=refresh_encyclopedia if resolved.model_provider in ("codex", "claude") else None,
                review_due=encyclopedia_review_due if unattended else None,
            )
            app.state.build_scheduler.start()
            # The Case Series hub (ADR 0022): fixed public requests on a
            # timer, off until chosen, and only on Domi; teaching points on
            # the Mac's own model connection.
            from .literature.cases import build_fetch_groups
            from .model.case_hub import CaseHub

            groups = (
                build_fetch_groups(
                    pubmed_fetcher=app.state.literature_fetcher,
                    timeout=resolved.literature_request_timeout,
                    max_results=resolved.cases_max_results,
                    contact_email=resolved.literature_contact_email,
                )
                if resolved.cases_enabled
                else []
            )
            app.state.case_hub = CaseHub(
                database_path=owner.database_path,
                groups=groups,
                turn_factory=owner.turn_factory if resolved.model_provider in ("codex", "claude") else None,
                model_mode=resolved.model_provider,
                fetches_here=resolved.cases_enabled and resolved.sync_role_name == "domi",
                feed_timeout=resolved.literature_request_timeout,
                contact_email=resolved.literature_contact_email,
                default_interval_hours=resolved.cases_interval_hours,
            )
            app.state.case_hub.start()
            app.state.host_turns = owner.host_turns
            app.state.literature_watcher = owner.watcher
            if resolved.model_provider in ("codex", "claude"):
                app.state.turn_factory = owner.turn_factory
            # The Socratic relay (feedback of 6 October): the phone's copy queues tutor
            # turns; the Mac, when the owner has the tutor open there, answers them.
            if resolved.sync_role_name == "foris" and resolved.sync_accept_token:
                from .model.relay import Relay

                app.state.relay = Relay()
            if (
                resolved.sync_role_name == "domi"
                and resolved.sync_peer_url
                and resolved.resolved_sync_token()
                and resolved.model_provider in ("codex", "claude")
            ):
                relay_task = asyncio.create_task(_relay_loop(owner.database_path, resolved, owner.turn_factory))
                app.state.relay_task = relay_task

            # The learner's folder (ADR 0012): laid out now, and scanned in the
            # background from the first moment, so a folder with hundreds of new
            # files never keeps the web app from opening.
            folder = current_sources_dir(resolved)
            if folder is not None:
                app.state.sources_folder = folder
                folder.mkdir(parents=True, exist_ok=True)
                folder_intake.scaffold(folder)
                folder_task = asyncio.create_task(
                    _watch_folder(app, owner.database_path, owner.source_dir, resolved.sources_scan_interval)
                )
            # Sources stored before pictures were kept get them now, in the
            # background: a long scan is read on-device page by page.
            backfill_task = asyncio.create_task(_pictures_in_background(owner.database_path, owner.source_dir))
            app.state.backfill_task = backfill_task
            if resolved.model_provider in ("codex", "claude") and resolved.sync_role_name != "foris":
                app.state.voicing_task = asyncio.create_task(_voice_waiting(app, owner.database_path, owner.source_dir, workspace=owner))
            if resolved.sync_peer_url and resolved.resolved_sync_token():
                # Domi pulls from and pushes to foris (ADR 0015),
                # on a timer, never at startup itself.
                sync_task = asyncio.create_task(
                    _sync_loop(owner.database_path, owner.source_dir, resolved, app)
                )

        try:
            yield
        finally:
            scheduler = getattr(app.state, "build_scheduler", None)
            if scheduler is not None:
                await scheduler.stop()
            hub = getattr(app.state, "case_hub", None)
            if hub is not None:
                await hub.stop()
            dissector = getattr(app.state, "dissector", None)
            if dissector is not None:
                # Cancelled, not stopped: its record stays "running", so the next start resumes it.
                await dissector.stop()
            compile_task = getattr(app.state, "encyclopedia_task", None)
            if compile_task is not None and not compile_task.done():
                compile_task.cancel()
                try:
                    await compile_task
                except (asyncio.CancelledError, Exception):
                    pass
            for task in (folder_task, backfill_task, parent_task, sync_task, getattr(app.state, "relay_task", None), getattr(app.state, "voicing_task", None)):
                if task is None:
                    continue
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
            scan_pool = getattr(app.state, "scan_pool", None)
            if scan_pool:
                scan_pool.shutdown(wait=False, cancel_futures=True)
            if app.state.narrator is not None:
                await asyncio.to_thread(app.state.narrator.close)
            await app.state.workspaces.aclose()
            if app.state.model_bridge is not None:
                await app.state.model_bridge.aclose()

    app = FastAPI(
        title="Vademecum",
        version=__version__,
        description="Program teaching material and resident-owned learning plans." if resolved.pilot_enabled else DESCRIPTION,
        lifespan=lifespan,
        openapi_url=None if resolved.pilot_enabled else "/api/openapi.json",
        docs_url=None if resolved.pilot_enabled else "/api/docs",
        redoc_url=None,
    )

    app.middleware("http")(log_requests)

    @app.middleware("http")
    async def no_store_for_api(request: Request, call_next) -> Response:
        """Private content is never cacheable, by any layer."""
        # The API can restart independently of the gateway. A pilot request
        # must never fall through to a local, implicit owner after a restart.
        profile = request.headers.get("x-vademecum-profile")
        if (profile == "hosted-pilot" and not resolved.pilot_enabled) or (
            profile == "personal" and (resolved.pilot_enabled or resolved.tenancy != "single")
        ):
            response = Response(status_code=503)
        else:
            response = await call_next(request)
        if request.url.path.startswith(API_PREFIX):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
        return response

    # Registered after the loggers so a refused request is still logged, and
    # before the routers so nothing mutating runs without it.
    origin.install(
        app,
        authorities=origin.allowed_authorities(resolved.port, resolved.web_port),
    )

    errors.install(app)

    if resolved.pilot_enabled:
        # A positive list, independent of the compatibility routers and SPA fallback.
        # The gateway serves the desk and authenticates its requests.
        from .api import routes_pilot

        routes_pilot.install(app, questions=resolved.questions_enabled)
        return app

    for router in (
        routes_health.router,
        routes_cases.router,
        routes_encyclopedia.router,
        routes_encyclopedia.board_router,
        routes_flashcards.router,
        routes_flashcards.preferences_router,
        routes_flashcards.activity_router,
        routes_socratic.router,
        routes_podcasts.router,
        routes_piles.router,
        routes_reports.router,
        routes_schedule.router,
        routes_sources.router,
        routes_tutor.router,
        routes_literature.router,
        routes_flags.router,
        routes_overview.router,
        routes_maintenance.router,
        routes_model.router,
        routes_workspace.router,
        routes_notes.router,
        routes_media.router,
        routes_sync.router,
        routes_learning.router,
    ):
        app.include_router(router, prefix=API_PREFIX)

    dist = static_root()
    if dist is not None:
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str) -> Response:
            """Serve built files; fall back to the shell for client routes. A wrong address under /api is no page."""
            if f"/{path}".startswith(f"{API_PREFIX}/"):
                raise HTTPException(404)
            # The shell and anything unhashed (the service worker, the manifest) are asked
            # for afresh every time: a browser that reused a stored page kept showing an old
            # app after an update (feedback of 8 October). Hashed build files under /assets
            # are immutable and cached as before.
            fresh = {"Cache-Control": "no-cache"}
            named = dist / path
            candidate = named.resolve() if os.path.isfile(named) else dist  # Any name may come here, also one no file can have.
            if dist in candidate.parents:
                return FileResponse(candidate, headers=fresh)
            return FileResponse(dist / "index.html", headers=fresh)

    return app
