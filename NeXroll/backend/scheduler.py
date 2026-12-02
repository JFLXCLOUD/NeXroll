from backend.sequence_conditions import normalize_server, sequence_block_to_play
import contextlib
import contextvars
import datetime
import json
import random
import threading
import time
from typing import List, Optional
import os
import sys
import requests
import re
import pytz

from sqlalchemy.orm import Session
from sqlalchemy import or_, func
import backend.models as models
from backend.plex_connector import PlexConnector
from backend import path_mapping
from backend import app_log
from backend import available_now
from backend.jellyfin_connector import JellyfinConnector
from backend.database import SessionLocal
from backend.shuffle_bag import shuffle_bag_sample
from backend.yearly_schedules import in_yearly_window
from backend.schedule_recurrence import parse_recurrence, recurrence_error, nth_weekday_matches, WEEKDAYS
from backend.library_trailers import eligible_library_trailers
from backend.trailer_filters import (filter_trailer_ratings, genre_json, genre_keys, genre_rotation_key,
                                     has_trailer_policy, match_playing_genre)
from backend.sequence_conditions import (
    PlaybackContext,
    block_to_play,
    describe_condition,
    has_conditions,
    needs_evaluation,
    skip_reason,
)
from backend.timeutil import utcnow

# Plex holds a fixed preroll list, so random picks (random blocks, random NeX-Up
# and Library Trailers blocks) and conditional blocks only change when NeXroll
# writes a new list. Movies started within one interval get the same picks.
# Three minutes keeps variety high; each rotation is a few small Plex requests,
# and the playback guard still holds a rotation while prerolls are playing.
ROTATION_INTERVAL_SECONDS = 180


def sequence_needs_rotation(blocks) -> bool:
    """Whether a sequence's list changes between applies, so Plex needs it rewritten.

    True for random category blocks, NeX-Up and Library Trailers blocks in
    random mode (their default), and conditional blocks, whose answer (time of
    day, trailers available) can change. A sequence of fixed blocks gives the
    same list every time, so rewriting it only costs Plex requests.
    """
    if isinstance(blocks, str):
        try:
            blocks = json.loads(blocks)
        except Exception:
            return False
    if not isinstance(blocks, list):
        return False

    def is_random(block) -> bool:
        if not isinstance(block, dict):
            return False
        block_type = str(block.get("type", "")).lower()
        if block_type == "random":
            return True
        if block_type in ("nexup_trailers", "library_trailers"):
            return str(block.get("mode", "random")).lower() == "random"
        return is_random(block.get("otherwise"))

    return any(is_random(b) for b in blocks) or has_conditions(blocks)


def _plex_took(result) -> bool:
    """Whether an apply reached Plex, or there is no Plex to reach.

    An ApplyResult is truthy when any server took it, and Jellyfin/Emby always
    do. A rotation or filler marked done on that alone skipped Plex whenever
    the playback guard held its write, until the next change.
    """
    return bool(result) and getattr(result, "plex", None) is not False


# Playback guard: how long a newly seen Plex video session holds back a
# preroll-list rewrite. Long enough for any preroll-and-trailer run; 0 is off.
DEFAULT_PLAYBACK_GUARD_MINUTES = 20
MAX_PLAYBACK_GUARD_MINUTES = 120


def normalize_playback_guard_minutes(value) -> int:
    """A stored or submitted guard window as whole minutes in 0..120."""
    if value is None or value == "":
        return DEFAULT_PLAYBACK_GUARD_MINUTES
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return DEFAULT_PLAYBACK_GUARD_MINUTES
    return max(0, min(MAX_PLAYBACK_GUARD_MINUTES, minutes))


# Logging helpers - direct file writes to avoid circular imports
class ApplyResult:
    """What happened on each delivery channel for one apply.

    NeXroll reaches media servers two opposite ways, and a single boolean could
    not describe both. Plex is a *push*: NeXroll writes paths into Plex's own
    preroll setting, and that call can fail. Jellyfin and Emby *pull*: their
    plugin asks `/plugin/intros` at playback time and reads the state this same
    tick is about to record, so there is nothing to fail at apply time - the
    channel is live whenever such a server is configured.

    Collapsing the two into one bool made the pull channel a hostage to the push
    one. Callers wrote `if applied_ok:` before recording the active category, so
    an unreachable Plex meant Jellyfin and Emby were never told what to play
    either, despite nothing being wrong with them.

    `bool(result)` is therefore "did at least one channel take this", which is
    the question those callers were always really asking. Each field is True,
    False, or None for "no such server configured".
    """

    __slots__ = ("plex", "plugin", "reason")

    def __init__(self, plex=None, plugin=None, reason=None):
        self.plex = plex
        self.plugin = plugin
        # Why nothing was sent, when it wasn't the servers' doing.
        self.reason = reason

    def __bool__(self) -> bool:
        return self.plex is True or self.plugin is True

    @property
    def configured(self) -> bool:
        """Whether any media server is set up at all."""
        return self.plex is not None or self.plugin is not None

    def describe(self) -> str:
        if self.reason:
            return self.reason
        bits = []
        for name, value in (("Plex", self.plex), ("Jellyfin/Emby", self.plugin)):
            if value is None:
                continue
            bits.append(f"{name}: {'ok' if value else 'failed'}")
        return ", ".join(bits) if bits else "no media server configured"

    def __repr__(self) -> str:
        return f"ApplyResult({self.describe()})"


def _plugin_channel(setting) -> Optional[bool]:
    """True when a Jellyfin or Emby server is configured, else None.

    Never False: the plugin pulls, so there is no delivery to fail here. What it
    serves is resolved from the database at playback time.
    """
    if setting and (getattr(setting, "jellyfin_url", None) or getattr(setting, "emby_url", None)):
        return True
    return None


def _generated_preroll_path(storage: str, template: str, theme: str) -> str:
    """Where a generated preroll lives when the block names no filename.

    The generator writes "<template_id>_preroll.mp4"; the theme never appears in
    the name. The original guess included it, so it never matched a real file -
    sequences authored before the builder recorded a filename lost their
    generated block silently. Prefer the real shape, keep the old one as a
    fallback in case anything on disk still uses it.
    """
    gen_dir = os.path.join(storage, "dynamic_prerolls")
    for candidate in (f"{template}_preroll.mp4", f"{template}_{theme}_preroll.mp4"):
        path = os.path.join(gen_dir, candidate)
        if os.path.exists(path):
            return path
    return os.path.join(gen_dir, f"{template}_preroll.mp4")


def _category_label(db, category_id) -> str:
    """'Name' for log lines, or "category <id>" when it can't be looked up."""
    try:
        cat = db.query(models.Category).filter(models.Category.id == category_id).first()
        if cat and cat.name:
            return f"'{cat.name}'"
    except Exception:
        pass
    return f"category {category_id}"


def _get_log_path():
    """The app.log the FastAPI app writes too (backend/app_log.py). It used to
    be resolved here separately and drifted: Docker bundles once missed every
    SCHEDULER line."""
    return app_log.log_path()


def _scheduler_log(msg: str, level: str = "INFO", event: bool = False):
    """Log scheduler messages with consistent formatting.

    Warnings and errors also go to the Logs page, and so do lines marked
    event=True: what the scheduler did (prerolls set or cleared, a change held
    back for playback). The page used to show only schedule edits; everything
    the scheduler actually did was in app.log alone.
    """
    level = (level or "INFO").upper()
    app_log.write_line(level, f"SCHEDULER: {msg}")
    if event or level in ("WARNING", "ERROR", "CRITICAL"):
        app_log.forward(level, "scheduler", msg, source=app_log.caller_name())


# Verbose lines are asked for many times a minute; read the setting at most
# every few seconds instead of on every line.
_verbose_cache = {"enabled": False, "checked": None}
# Set by quiet_verbose() for a request thread that evaluates schedules many
# times (the Timing step's run preview); other threads keep logging.
_verbose_quiet = contextvars.ContextVar("nexroll_scheduler_verbose_quiet", default=False)


@contextlib.contextmanager
def quiet_verbose():
    token = _verbose_quiet.set(True)
    try:
        yield
    finally:
        _verbose_quiet.reset(token)


def _scheduler_verbose(msg: str):
    """Log verbose scheduler messages (only if verbose logging enabled)"""
    if _verbose_quiet.get():
        return
    try:
        now = time.monotonic()
        if _verbose_cache["checked"] is None or now - _verbose_cache["checked"] >= 5:
            db = SessionLocal()
            try:
                setting = db.query(models.Setting).first()
                _verbose_cache["enabled"] = bool(setting and getattr(setting, 'verbose_logging', False))
                _verbose_cache["checked"] = now
            finally:
                db.close()
        if _verbose_cache["enabled"]:
            app_log.write_line("DEBUG", f"SCHEDULER: {msg}")
            app_log.forward("DEBUG", "scheduler", msg, source=app_log.caller_name())
    except Exception:
        pass


def _localized_now(db: Session = None) -> datetime.datetime:
    """
    Return "now" as a naive datetime representing wall-clock time in the
    app's configured Setting.timezone, for comparison against schedule
    start/end dates and recurrence time-ranges (which are stored as naive
    local datetimes/strings).

    Deliberately uses datetime.now(tz) — which derives local time from the
    system's UTC clock plus pytz's bundled IANA database — rather than the
    bare datetime.now() the scheduler used previously, which just reads
    whatever local time the OS/container reports. Those can silently
    diverge (e.g. a container missing tzdata, or TZ set but not actually
    honored by the base image) even when Setting.timezone is configured
    correctly, which is what let the scheduler evaluate schedules against
    the wrong day/hour while the UI's own clock (browser-side) stayed correct.
    """
    own_session = db is None
    if own_session:
        db = SessionLocal()
    try:
        setting = db.query(models.Setting).first()
        tz_name = getattr(setting, "timezone", None) if setting else None
    except Exception:
        tz_name = None
    finally:
        if own_session:
            db.close()
    try:
        tz = pytz.timezone(tz_name or "UTC")
    except Exception:
        tz = pytz.utc
    return datetime.datetime.now(tz).replace(tzinfo=None)

def filtered_nexup_trailers(block: dict, db, context=None) -> list:
    """The eligible NeX-Up pool for a block or rule, without sampling or
    consuming rotation state: source, ratings, then the playing genre."""
    rows = filter_trailer_ratings(eligible_nexup_trailers(db, block.get("source", "both")), block)
    return match_playing_genre(rows, block, context)


def resolve_nexup_trailer_block(block: dict, db, rotation_key=None,
                                context: Optional[PlaybackContext] = None) -> list:
    """Resolve a 'nexup_trailers' sequence/filler step to ordered trailer rows.

    The single implementation: main.py imports this one. Honors:
      source: 'both'|'movies'|'tv'   mode: 'random'|'sequential'   count: int
      match_playing / match_playing_only: see match_playing_genre
    Random = sample; Sequential = soonest release first. Eligible = any
    downloaded + enabled trailer whose file exists (NOT filtered by release
    date).
    """
    source = str(block.get("source", "both")).lower()
    mode = str(block.get("mode", "random")).lower()
    try:
        count = int(block.get("count") or 2)
    except Exception:
        count = 2
    count = max(count, 1)

    rows = filtered_nexup_trailers({**block, "source": source}, db, context)
    if not rows:
        return []
    if mode == "sequential":
        rows.sort(key=lambda t: (t.release_date is None, t.release_date))
        return rows[:count]
    rotation_key = genre_rotation_key(rotation_key, block, context)
    if rotation_key is not None:
        return shuffle_bag_sample(rotation_key, rows, count)
    if len(rows) > count:
        return random.sample(rows, count)
    random.shuffle(rows)
    return rows


def eligible_nexup_trailers(db, source: str = "both") -> list:
    """Every NeX-Up trailer a trailer block could play: downloaded, enabled,
    and with its file on disk. Shared by the block and by the Advanced-mode
    "trailers available" condition, so the two can never disagree."""
    source = str(source or "both").lower()
    rows = []
    if source in ("movies", "both"):
        rows += [t for t in db.query(models.ComingSoonTrailer).filter(
            models.ComingSoonTrailer.status == 'downloaded',
            models.ComingSoonTrailer.is_enabled == True,
        ).all() if t.local_path and os.path.exists(t.local_path)]
    if source in ("tv", "both"):
        rows += [t for t in db.query(models.ComingSoonTVTrailer).filter(
            models.ComingSoonTVTrailer.status == 'downloaded',
            models.ComingSoonTVTrailer.is_enabled == True,
        ).all() if t.local_path and os.path.exists(t.local_path)]
    return rows


def reconcile_nexup_trailer_status(db) -> int:
    """Promote trailers that downloaded but were left marked 'pending'.

    The scheduler's auto-sync used to build its rows without an explicit
    status, so they took the model default 'pending' even when the download
    succeeded. Since eligible_nexup_trailers() above (and every other NeX-Up
    query) keys on status == 'downloaded', those trailers were never offered
    to a trailer block and never expired: a library synced only by the
    scheduler could hold a pool of exactly zero eligible trailers while the
    files sat there playable on disk.

    The write sites set the status now, but existing databases still carry the
    bad rows, so this runs once at startup to repair them. A row qualifies
    only with a downloaded_at AND its file still on disk, so nothing that did
    not genuinely finish downloading gets promoted. Rows at 'downloading' are
    left alone: those are in flight, or were interrupted, and are not ours to
    reinterpret. Returns the number of rows repaired, and does not commit.
    """
    repaired = 0
    for model in (models.ComingSoonTrailer, models.ComingSoonTVTrailer):
        stale = db.query(model).filter(
            or_(model.status == None, model.status == 'pending'),  # noqa: E711
            model.local_path != None,  # noqa: E711
            model.downloaded_at != None,  # noqa: E711
        ).all()
        for t in stale:
            try:
                if t.local_path and os.path.exists(t.local_path):
                    t.status = 'downloaded'
                    repaired += 1
            except Exception:
                continue
    return repaired


def playback_context(db, media_type: Optional[str] = None,
                     now: Optional[datetime.datetime] = None,
                     item_id: Optional[str] = None,
                     server_type: Optional[str] = None,
                     genres: Optional[list] = None, audio_format: Optional[str] = None,
                     tags: Optional[list] = None, file_path: Optional[str] = None) -> PlaybackContext:
    """The facts a block condition may ask about, for one resolution pass.

    ``media_type`` is what is about to play when the caller knows it: the
    Jellyfin/Emby plugin sends it with every request, and Plex only ever runs
    prerolls before movies, so its apply paths pass "movie".

    Genres come from ``genres`` when the caller already has them (a preview),
    or are looked up from the playing Jellyfin/Emby server by ``item_id`` - and
    only if a genre rule actually asks. Plex callers pass neither, so genre
    rules are unknown there and count as not met. ``tags`` and ``file_path``
    work the same way for tag and file path rules.
    """
    looked_up = {}

    def details():
        # One request answers both genre and TMDB id, and only if asked.
        if "item" not in looked_up:
            looked_up["item"] = None
            if item_id:
                from backend.media_genres import item_details
                looked_up["item"] = item_details(db, item_id, server_type)
        return looked_up["item"]

    def genre_lookup():
        if genres is not None:
            return list(genres)
        found = details()
        return None if found is None else found.get("genres")

    def tag_lookup():
        if tags is not None:
            return list(tags)
        found = details()
        return None if found is None else (found.get("tags") or [])

    def path_lookup():
        if file_path is not None:
            return file_path
        return (details() or {}).get("path")

    audio_found = {}
    def audio_lookup():
        from backend.media_audio import item_audio, FORMATS
        if 'value' not in audio_found:
            audio_found['value'] = ({'default': audio_format, 'formats': [audio_format], 'complete': True}
                                    if audio_format in FORMATS else item_audio(db, item_id, server_type))
        return audio_found['value']

    context = PlaybackContext(
        now=now or _localized_now(db),
        media_type=(str(media_type).lower() if media_type else None),
        server=normalize_server(server_type),
        trailer_count=lambda source: len(eligible_nexup_trailers(db, source)),
        genre_lookup=genre_lookup,
        tag_lookup=tag_lookup,
        path_lookup=path_lookup,
        tmdb_lookup=lambda: (details() or {}).get("tmdb"),
        audio_lookup=audio_lookup,
    )
    def count_pool(rule):
        pool = rule.get("pool", "upcoming")
        if pool == "library":
            return len(filtered_library_trailers(rule, db, context))
        if pool == "upcoming":
            return len(filtered_nexup_trailers(rule, db, context))
        return None
    context.trailer_pool_count = count_pool
    return context



def filtered_library_trailers(block: dict, db, context=None) -> list:
    """The full eligible pool, without sampling or consuming rotation state."""
    rows = filter_trailer_ratings(eligible_library_trailers(db), block)

    wanted = genre_keys(block.get("genres") or [])
    if wanted:
        rows = [r for r in rows if genre_keys(r.genre_list()) & wanted]
    if context is not None:
        playing_tmdb = context.tmdb_id()
        if playing_tmdb:
            rows = [r for r in rows if str(r.tmdb_id or "") != playing_tmdb]
    return match_playing_genre(rows, block, context)


def resolve_library_trailer_block(block: dict, db, rotation_key=None,
                                  context: Optional[PlaybackContext] = None) -> list:
    """Resolve a 'library_trailers' block to LibraryTrailer rows.

      count: int     mode: 'random' | 'newest' (most recently added movies)
      genres: [..]   only trailers for movies with any of these genres
      match_playing: prefer trailers sharing a genre with what is about to
                     play (Jellyfin/Emby); falls back to the whole pool when
                     none do, or when the genre isn't known (Plex), unless
                     match_playing_only is set, which plays none instead

    The trailer for the movie that is about to play is never picked for it.
    """
    try:
        count = max(int(block.get("count") or 2), 1)
    except (TypeError, ValueError):
        count = 2
    rows = filtered_library_trailers(block, db, context)
    if not rows:
        return []
    if str(block.get("mode", "random")).lower() == "newest":
        rows.sort(key=lambda r: r.added_to_library or datetime.datetime.min, reverse=True)
        return rows[:count]
    rotation_key = genre_rotation_key(rotation_key, block, context)
    if rotation_key is not None:
        return shuffle_bag_sample(rotation_key, rows, count)
    random.shuffle(rows)
    return rows[:count]


def _nexup_storage(db) -> Optional[str]:
    setting = db.query(models.Setting).first()
    return getattr(setting, "nexup_storage_path", None) if setting else None


def resolve_block_paths(block: dict, db, rotation_key=None,
                        fallback_category_id: Optional[int] = None,
                        log_prefix: str = "Sequence",
                        context: Optional[PlaybackContext] = None) -> List[str]:
    """Resolve one sequence block to the absolute paths it plays, in order.

    The single definition of what every block type means. The Plex apply
    paths, the manual Apply button and the Jellyfin/Emby plugin all call this,
    so a sequence plays the same thing whichever server it reaches. Files that
    are missing on disk are skipped rather than handed to a media server.
    """
    try:
        block_type = str(block.get("type", "")).lower()
    except Exception:
        return []
    paths: List[str] = []

    if block_type in {"random", "sequential"}:
        picks = resolve_category_sequence_block(
            block,
            db,
            fallback_category_id=fallback_category_id,
            rotation_key=rotation_key,
        )
        if not picks:
            raw_category_id = (
                block.get("category_id") or block.get("categoryId") or fallback_category_id
            )
            _scheduler_log(
                f"{log_prefix}: No prerolls with valid files for category {raw_category_id}",
                level="WARNING",
            )
        paths.extend(os.path.abspath(p.path) for p in picks)

    elif block_type == "fixed":
        pids: List[int] = []
        try:
            ids_array = block.get("preroll_ids")
            if ids_array and isinstance(ids_array, list):
                pids = [int(x) for x in ids_array if x]
            else:
                pid = int(block.get("preroll_id") or 0)
                if pid:
                    pids = [pid]
        except (TypeError, ValueError):
            pids = []
        for pid in pids:
            p = db.query(models.Preroll).filter(models.Preroll.id == pid).first()
            if p and p.path and os.path.exists(p.path):
                paths.append(os.path.abspath(p.path))

    elif block_type == "nexup_trailers":
        picked = resolve_nexup_trailer_block(block, db, rotation_key=rotation_key, context=context)
        if picked:
            paths.extend(os.path.abspath(t.local_path) for t in picked)
        else:
            _scheduler_log(
                f"{log_prefix}: No NeX-Up trailers available (source={block.get('source', 'both')})",
                level="WARNING",
            )

    elif block_type == "library_trailers":
        picked = resolve_library_trailer_block(block, db, rotation_key=rotation_key, context=context)
        if picked:
            paths.extend(os.path.abspath(t.local_path) for t in picked)
        else:
            _scheduler_log(f"{log_prefix}: No library trailers available for this block", level="WARNING")

    elif block_type == "coming_soon_list":
        layout = str(block.get("layout", "grid")).lower()
        storage = _nexup_storage(db)
        if storage:
            video_file = os.path.join(storage, "dynamic_prerolls", f"coming_soon_{layout}.mp4")
            if os.path.exists(video_file):
                paths.append(os.path.abspath(video_file))
            else:
                _scheduler_log(f"{log_prefix}: Coming Soon List video not found: {video_file}", level="WARNING")
        else:
            _scheduler_log(f"{log_prefix}: NeX-Up storage path not configured for Coming Soon List", level="WARNING")

    elif block_type == "dynamic_preroll":
        # A specific already-generated NeX-Up video (preferred), or the
        # legacy template+theme combination for older saved sequences.
        storage = _nexup_storage(db)
        if storage:
            filename = block.get("filename")
            if filename:
                video_file = os.path.join(storage, "dynamic_prerolls", os.path.basename(str(filename)))
            else:
                template = str(block.get("template", "coming_soon")).lower()
                theme = str(block.get("theme", "midnight")).lower()
                video_file = _generated_preroll_path(storage, template, theme)
            if os.path.exists(video_file):
                paths.append(os.path.abspath(video_file))
            else:
                _scheduler_log(f"{log_prefix}: Generated preroll not found: {video_file}", level="WARNING")
        else:
            _scheduler_log(f"{log_prefix}: NeX-Up storage path not configured for generated preroll", level="WARNING")

    elif block_type == "separator":
        # Timed blank/black gap between blocks
        try:
            duration = float(block.get("duration") or 3)
        except (TypeError, ValueError):
            duration = 3.0
        storage = _nexup_storage(db)
        if storage:
            try:
                from backend.dynamic_preroll import DynamicPrerollGenerator
                output_dir = os.path.join(storage, "dynamic_prerolls")
                os.makedirs(output_dir, exist_ok=True)
                blank_path = DynamicPrerollGenerator(output_dir).generate_blank_video(duration)
                if blank_path:
                    paths.append(os.path.abspath(blank_path))
                else:
                    _scheduler_log(f"{log_prefix}: Could not generate blank pause video (FFmpeg missing?)", level="WARNING")
            except Exception as e:
                _scheduler_log(f"{log_prefix}: Error generating pause block: {e}", level="ERROR")
        else:
            _scheduler_log(f"{log_prefix}: NeX-Up storage path not configured for pause block", level="WARNING")

    return paths


def resolve_sequence_paths(blocks, db, rotation_scope: tuple,
                           fallback_category_id: Optional[int] = None,
                           context: Optional[PlaybackContext] = None,
                           log_prefix: str = "Sequence") -> List[str]:
    """Resolve a whole sequence to ordered paths, honouring block conditions.

    ``rotation_scope`` identifies the caller (e.g. ("plex", "schedule", 7)) so
    each block keeps its own shuffle rotation. A conditional block that does
    not hold is replaced by its ``otherwise`` block, which rotates separately,
    or skipped.
    """
    if not isinstance(blocks, list):
        return []
    ctx = context
    paths: List[str] = []
    for block_index, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        rotation_key = (*rotation_scope, "block", block_index)
        chosen = block
        if needs_evaluation(blocks, block_index):
            if ctx is None:
                ctx = playback_context(db)
            chosen = sequence_block_to_play(blocks, block_index, ctx)
            if chosen is not block:
                summary = describe_condition(block.get("condition"))
                if chosen is None:
                    _scheduler_log(f"{log_prefix}: Skipped block {block_index + 1} ({block.get('type')}): "
                                   f"{skip_reason(blocks, block_index, ctx)}")
                    continue
                _scheduler_log(f"{log_prefix}: Block {block_index + 1} ({block.get('type')}) condition not met "
                               f"({summary}); playing its alternative ({chosen.get('type')})")
                rotation_key = (*rotation_key, "otherwise")
        chosen_type = str(chosen.get("type", "")).lower()
        if ctx is None and (chosen_type == "library_trailers"
                            or (chosen_type == "nexup_trailers" and chosen.get("match_playing"))):
            ctx = playback_context(db)
        paths.extend(resolve_block_paths(
            chosen,
            db,
            rotation_key=rotation_key,
            fallback_category_id=fallback_category_id,
            log_prefix=log_prefix,
            context=ctx,
        ))
    return paths


def sequence_pool_paths(blocks, db, fallback_category_id: Optional[int] = None) -> List[str]:
    """Every file a sequence could play, for the Emby plugin's file cache.

    Emby plays only intros it cached ahead of time, and fills that cache by
    asking for the whole pool with no item in view. Resolving the sequence for
    that request gave one random pick per block and left out every branch that
    depends on the item, so a genre-matched block never reached Emby's cache
    and never played there. This lists each block and its Otherwise in full
    (a random block's whole category, every eligible trailer), and samples
    nothing, so no shuffle rotation moves.
    """
    paths: List[str] = []
    for block in blocks if isinstance(blocks, list) else []:
        if not isinstance(block, dict):
            continue
        for candidate in (block, block.get("otherwise")):
            if not isinstance(candidate, dict):
                continue
            block_type = str(candidate.get("type", "")).lower()
            if block_type == "random":
                picks = resolve_category_sequence_block({**candidate, "count": 1_000_000}, db,
                                                        fallback_category_id=fallback_category_id)
                paths.extend(os.path.abspath(p.path) for p in sorted(picks, key=lambda p: p.id))
            elif block_type == "nexup_trailers":
                paths.extend(os.path.abspath(t.local_path) for t in filtered_nexup_trailers(candidate, db))
            elif block_type == "library_trailers":
                paths.extend(os.path.abspath(t.local_path) for t in filtered_library_trailers(candidate, db))
            else:
                paths.extend(resolve_block_paths(candidate, db, fallback_category_id=fallback_category_id,
                                                 log_prefix="[PLUGIN cache]"))
    return list(dict.fromkeys(paths))


def _has_valid_sequence(schedule) -> bool:
    """Check if a schedule has a valid, non-empty sequence definition.
    Returns False for None, empty string, 'null', '[]', or any non-list JSON.
    """
    raw = getattr(schedule, "sequence", None) if schedule else None
    if not raw:
        return False
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped or stripped in ("null", "[]", "''", '""'):
            return False
        try:
            parsed = json.loads(stripped)
            return isinstance(parsed, list) and len(parsed) > 0
        except Exception:
            return False
    if isinstance(raw, list):
        return len(raw) > 0
    return False


def _trailer_category(db, setting, tv: bool):
    """The NeX-Up Movie or TV Trailers system category, or None."""
    category_id = getattr(setting, "nexup_tv_category_id" if tv else "nexup_category_id", None) if setting else None
    category = None
    if category_id:
        category = db.query(models.Category).filter(models.Category.id == category_id).first()
    if category is None:
        name = "NeX-Up TV Trailers" if tv else "NeX-Up Movie Trailers"
        category = db.query(models.Category).filter(models.Category.name == name).first()
    return category


def ensure_trailer_prerolls(db) -> int:
    """Give every downloaded NeX-Up trailer a preroll in its trailer category.

    Schedules, category counts, the Jellyfin/Emby plugin and verification all
    read a category's prerolls, but only some download paths (the Upcoming
    tab's Download, Add trailer, auto-sync with a category set) created one for
    a trailer. A full sync never did, so a schedule set to "NeX-Up Movie
    Trailers" applied nothing while the trailers sat on disk. This fills the
    gap for any trailer whose file exists; ``enabled`` follows the trailer's
    own switch. Existing prerolls are left alone. Returns how many were made.
    """
    setting = db.query(models.Setting).first()
    created = 0
    for model, tv in ((models.ComingSoonTrailer, False), (models.ComingSoonTVTrailer, True)):
        category = _trailer_category(db, setting, tv)
        if category is None:
            continue
        trailers = db.query(model).filter(model.local_path.isnot(None)).all()
        if not trailers:
            continue
        known = {}
        for row in db.query(models.Preroll.path).all():
            if row.path:
                known[os.path.normcase(os.path.normpath(row.path))] = True
        for trailer in trailers:
            if (trailer.status or "") == "downloading" or not os.path.isfile(trailer.local_path):
                continue
            key = os.path.normcase(os.path.normpath(trailer.local_path))
            if key in known:
                continue
            title = trailer.title or os.path.basename(trailer.local_path)
            if tv and getattr(trailer, "season_number", None):
                title = f"{title} S{trailer.season_number}"
            preroll = models.Preroll(
                filename=os.path.basename(trailer.local_path),
                display_name=f"[Trailer] {title}",
                path=trailer.local_path,
                category_id=category.id,
                description=f"NeX-Up trailer for {title}",
                duration=trailer.duration_seconds,
                file_size=int(trailer.file_size_mb * 1024 * 1024) if trailer.file_size_mb else None,
                managed=True,
                enabled=bool(trailer.is_enabled) if trailer.is_enabled is not None else True,
            )
            preroll.categories.append(category)
            db.add(preroll)
            known[key] = True
            created += 1
    if created:
        db.commit()
    return created


def drop_trailer_prerolls(db, path) -> int:
    """Delete the preroll rows for a trailer file that is being removed.

    ensure_trailer_prerolls() gives each downloaded trailer a preroll in its
    trailer category. Removing the trailer when its movie arrived left that
    preroll behind, so a schedule on the category kept sending Plex a file
    that was gone. The caller commits.
    """
    if not path:
        return 0
    rows = db.query(models.Preroll).filter(models.Preroll.path == path).all()
    for row in rows:
        db.delete(row)
    return len(rows)


def prerolls_for_category_query(db, category_id):
    """
    Single source of truth for "which prerolls are eligible for this category."

    Returns a SQLAlchemy Query (not a list) for prerolls that:
      - Belong to the category via legacy `category_id` OR many-to-many `categories`.
      - Have `enabled` either True or NULL (NULL covers legacy rows that pre-date
        the v1.13.10 enabled column; NeX-Up trailers the user disabled have
        enabled=False and are excluded).

    Callers typically chain `.all()`. Before this helper existed, the same logic
    was duplicated across the scheduler's five apply paths, the manual
    sequence-apply endpoint, and the Jellyfin/Emby plugin resolver — and the
    enabled filter had to be added to each independently (NEXUP-1, SEQUENCING-1,
    PLUGIN-2). Future fixes/extensions should land here once.
    """
    return (
        db.query(models.Preroll)
        .outerjoin(
            models.preroll_categories,
            models.Preroll.id == models.preroll_categories.c.preroll_id,
        )
        .filter(
            or_(
                models.Preroll.category_id == category_id,
                models.preroll_categories.c.category_id == category_id,
            )
        )
        .filter(
            or_(models.Preroll.enabled == True, models.Preroll.enabled.is_(None))
        )
        .distinct()
    )


def _priority(schedule) -> int:
    value = getattr(schedule, "priority", 5)
    return 5 if value is None else value


def select_schedules(active):
    """Which of the schedules in their window plays, as the scheduler decides.

    Returns ``(kind, winner, blend)``:

    - ``("exclusive", s, [])``: an exclusive schedule wins outright (highest
      priority, then earliest end, then lowest id);
    - ``("blend", None, [s, ...])``: no exclusive one, and two or more with
      blend on; they take turns, one per rotation interval;
    - ``("priority", s, [])``: otherwise the highest priority wins (then
      earliest end, earliest start, lowest id);
    - ``("none", None, [])``: nothing is in its window.

    The dashboard asks the same question for now and for the next schedule's
    start, so it says what the scheduler will do rather than guessing.
    """
    if not active:
        return "none", None, []
    exclusive = [s for s in active if getattr(s, "exclusive", False)]
    if exclusive:
        exclusive.sort(key=lambda s: (-_priority(s), s.end_date or datetime.datetime.max, s.id))
        return "exclusive", exclusive[0], []
    blend = [s for s in active if getattr(s, "blend_enabled", False)]
    if len(blend) >= 2:
        return "blend", None, blend
    ranked = sorted(active, key=lambda s: (-_priority(s), s.end_date or datetime.datetime.max,
                                           s.start_date or datetime.datetime.min, s.id))
    return "priority", ranked[0], []


def category_preroll_count(db, category_id) -> int:
    """Enabled prerolls in a category: what a schedule on it can play."""
    if not category_id:
        return 0
    return prerolls_for_category_query(db, category_id).count()


def schedule_can_play(db, schedule) -> bool:
    """Whether a schedule has anything to give a media server.

    A category with no enabled prerolls can't be applied, so Plex keeps the
    list it had. Sequences decide at apply time (a conditional one may play
    nothing on purpose), so they count as playable here.
    """
    if _has_valid_sequence(schedule):
        return True
    category_id = getattr(schedule, "category_id", None)
    return bool(category_id) and prerolls_for_category_query(db, category_id).first() is not None


def resolve_category_sequence_block(
    block: dict,
    db: Session,
    fallback_category_id: int | None = None,
    rotation_key=None,
) -> list[models.Preroll]:
    """Resolve a random/sequential category block to eligible preroll rows.

    Sequential blocks use ascending database ID as their stable order. Random
    blocks sample from that same stable pool. Both modes share the canonical
    category-membership/enabled filter and omit missing media files. Legacy
    ``categoryId`` input is accepted alongside ``category_id``.
    """
    if not isinstance(block, dict):
        return []

    block_type = str(block.get("type", "")).lower()
    if block_type not in {"random", "sequential"}:
        return []

    raw_category_id = block.get("category_id")
    if raw_category_id in (None, ""):
        raw_category_id = block.get("categoryId")
    if raw_category_id in (None, ""):
        raw_category_id = fallback_category_id
    try:
        category_id = int(raw_category_id)
    except (TypeError, ValueError):
        return []
    if category_id <= 0:
        return []

    try:
        count = max(int(block.get("count") or 1), 1)
    except (TypeError, ValueError):
        count = 1

    pool = (
        prerolls_for_category_query(db, category_id)
        .order_by(models.Preroll.id.asc())
        .all()
    )
    pool = [preroll for preroll in pool if preroll.path and os.path.exists(preroll.path)]
    if not pool:
        return []

    selected_count = min(count, len(pool))
    if block_type == "random":
        if rotation_key is not None:
            return shuffle_bag_sample(rotation_key, pool, selected_count)
        if len(pool) > selected_count:
            return random.sample(pool, selected_count)
        # Asking for the whole pool is still a random block: shuffle it rather
        # than falling through to the sequential return, which handed back
        # ascending id order every single time.
        shuffled = list(pool)
        random.shuffle(shuffled)
        return shuffled
    return pool[:selected_count]


class Scheduler:
    def __init__(self):
        self.running = False
        self.thread = None
        # Recent per-item apply dedupe and override TTL (seconds)
        self._last_applied: dict[str, datetime.datetime] = {}
        # Track last logged state to prevent duplicate log spam
        self._last_logged_state = None
        self._last_logged_time = None
        # Track last verification time to prevent constant Plex API calls
        self._last_verification_time: Optional[datetime.datetime] = None
        self._verification_interval_seconds: float = 300.0  # Check every 5 minutes
        # Configurable scheduler check interval (seconds) - default 60s, can be overridden via SCHEDULER_INTERVAL env var
        self._scheduler_check_interval: float = float(os.environ.get('SCHEDULER_INTERVAL', '60.0'))
        # Track last rotation time for random blocks (schedule_id -> last_rotation_time)
        self._last_rotation_time: dict[int, datetime.datetime] = {}
        self._rotation_interval_seconds: float = float(ROTATION_INTERVAL_SECONDS)
        # Filler last written to Plex by this process ("category:4", ...), so a
        # filler is written when it starts or after a restart, not every tick.
        self._filler_key: Optional[str] = None
        # Blend: which schedules are blending and when the pick last changed.
        # A blend re-picks once per rotation interval, not every tick.
        self._blend_key: Optional[str] = None
        self._blend_rotated_at: Optional[datetime.datetime] = None
        # (blend key, schedule id) picked but not yet taken by Plex.
        self._blend_pending: Optional[tuple] = None
        # Blend last announced in app.log, and the partners last reported as
        # left out (no prerolls), so neither is logged again every minute.
        self._blend_announced: Optional[str] = None
        self._blend_skipped_logged: Optional[tuple] = None
        # Clear When Inactive emptied Jellyfin/Emby's state but the playback
        # guard (or a failure) kept Plex's list; retried each tick.
        self._plex_clear_pending: bool = False
        # Set while re-applying for a rotation, so routine rewrites stay out of
        # the Logs page's Events (they are still in app.log).
        self._routine_apply: bool = False
        # (schedule id, category id) whose apply the playback guard held. The
        # dashboard switches to it at once, so without this only the
        # five-minute verification retried it; now every tick does.
        self._plex_pending: Optional[tuple] = None
        # Playback guard. Plex resolves the preroll list lazily while it plays,
        # so a rewrite mid-playback makes it hang on the next entry. These track
        # a short-lived session probe and how long a write has been waiting.
        self._session_probe_at: Optional[datetime.datetime] = None
        self._session_probe_count: Optional[int] = None
        self._session_probe_ttl_seconds: float = 15.0
        # Later looks before a write (_confirm_nothing_playing), and the probe
        # time of a look that already finished a series, so it isn't repeated.
        self._confirm_probe_offsets: tuple = self._CONFIRM_PROBE_OFFSETS
        self._probe_confirmed_at: Optional[datetime.datetime] = None
        self._sleep = time.sleep
        # A rewrite of Plex's list asked for by request_plex_refresh(), and why.
        self._refresh_reason: Optional[str] = None
        self._refresh_requested_at: Optional[datetime.datetime] = None
        # The last list Plex took ({"at", "what"}) and the files from it found
        # gone (_check_listed_files acts once per set).
        self._last_plex_write: Optional[dict] = None
        self._missing_listed: frozenset = frozenset()
        # Plex has the empty list NeXroll last gave it (nothing to play), so a
        # clear doesn't write it again every rotation; and the empty category
        # last reported, so that warning isn't repeated every check.
        self._plex_list_empty: bool = False
        self._empty_category_logged: Optional[int] = None
        # Video sessions by key -> when NeXroll first saw them. A rewrite waits
        # only for sessions seen within the window (see _count_sessions_in_preroll_window).
        self._session_first_seen: dict = {}
        # Video sessions by key -> what was playing, at which position, and
        # whether the main item has been seen playing (past its prerolls).
        self._session_progress: dict = {}
        self._session_probe_blocking: Optional[int] = None
        # Settings > General > Playback guard; 0 turns the guard off.
        self._preroll_window_seconds: float = DEFAULT_PLAYBACK_GUARD_MINUTES * 60.0
        self._deferred_write_since: Optional[datetime.datetime] = None
        self._deferred_write_context: Optional[str] = None
        # Paths currently published to Plex, so retention never deletes a file
        # that is sitting in the active preroll list.
        self._applied_local_paths: set = set()
        # Track blend mode state for verification
        self._blend_mode_active: bool = False
        self._blend_expected_preroll: Optional[str] = None
        # Track last NeX-Up auto-sync time
        self._last_nexup_sync_time: Optional[datetime.datetime] = None
        # Track last log-retention cleanup (runs ~once/day from the loop)
        self._last_log_cleanup_time: Optional[datetime.datetime] = None
        self._last_trailer_cleanup_time: Optional[datetime.datetime] = None
        self._last_holiday_date_refresh_day: Optional[datetime.date] = None
        # API-triggered checks and the background loop can fire together. Keep
        # schedule evaluation/application single-threaded so they cannot race
        # while updating Plex and the persisted active state. RLock is required
        # because verification can request an immediate re-evaluation.
        self._schedule_check_lock = threading.RLock()
        # Automatic preroll-folder scan runs in its own isolated thread so it can
        # never block or crash the scheduler loop.
        self._last_preroll_scan_time: Optional[datetime.datetime] = None
        self.autoscan_thread = None
        self._autoscan_running = False

    def start(self):
        """Start the scheduler in a background thread.

        Resilient: if the flag says running but the thread has actually died,
        restart it. This means hitting Start always revives a stuck scheduler
        instead of being a no-op."""
        thread_alive = bool(self.thread and self.thread.is_alive())
        if not self.running or not thread_alive:
            self.running = True
            self.thread = threading.Thread(target=self._run_scheduler, name="nexroll-scheduler")
            self.thread.daemon = True
            self.thread.start()
        # Start the isolated auto-scan thread separately so the scheduler's
        # lifecycle is independent of folder scanning.
        autoscan_alive = bool(self.autoscan_thread and self.autoscan_thread.is_alive())
        if not self._autoscan_running or not autoscan_alive:
            self._autoscan_running = True
            self.autoscan_thread = threading.Thread(target=self._run_autoscan_loop, name="nexroll-autoscan")
            self.autoscan_thread.daemon = True
            self.autoscan_thread.start()

    def stop(self):
        """Stop the scheduler"""
        self.running = False
        self._autoscan_running = False
        if self.thread:
            self.thread.join()

    def trigger_immediate_check(self, wait_seconds: float = 2.0) -> None:
        """
        Run a single scheduler tick right now, outside the normal 60-second loop.
        Useful after operations that invalidate the current applied state — e.g. a
        category was deleted, a schedule was toggled, settings changed — so the
        dashboard and Plex reflect the new winner without waiting up to a minute.
        Safe to call from any request handler; failures are logged but do not raise.

        The tick runs in its own thread and the caller waits up to
        ``wait_seconds``: a tick that writes Plex looks at its sessions again
        over 7 seconds first (_confirm_nothing_playing), and saving a schedule
        shouldn't hang on that. A tick with nothing to write is done well
        within the wait, as before.
        """
        def run():
            try:
                self._check_and_execute_schedules()
            except Exception as e:
                _scheduler_log(f"trigger_immediate_check failed: {e}", level="ERROR")

        worker = threading.Thread(target=run, name="nexroll-immediate-check", daemon=True)
        worker.start()
        worker.join(wait_seconds)

    def _run_scheduler(self):
        """Main scheduler loop - runs based on SCHEDULER_INTERVAL (default 60s)"""
        _scheduler_log(f"Scheduler started (interval: {self._scheduler_check_interval}s)")
        # Run an immediate schedule check on startup to correct any stale state
        # (e.g., after a reboot, the active_category may be from a schedule that's no longer active)
        try:
            _scheduler_log("Running startup schedule verification...")
            self._check_and_execute_schedules()
            # Force an immediate Plex verification on startup (bypass the 5-min cooldown)
            self._last_verification_time = None
            self._verify_and_reapply_if_needed()
            _scheduler_log("Startup verification complete")
        except Exception as e:
            _scheduler_log(f"Startup verification error: {e}", level="ERROR")
        while self.running:
            try:
                self._check_and_execute_schedules()
            except Exception as e:
                _scheduler_log(f"Schedule check error: {e}", level="ERROR")
            try:
                # Periodically verify Plex has the correct prerolls set
                self._verify_and_reapply_if_needed()
            except Exception as e:
                _scheduler_log(f"Verification error: {e}", level="ERROR")
            try:
                # Check for NeX-Up auto-sync
                self._check_nexup_auto_sync()
            except Exception as e:
                _scheduler_log(f"NeX-Up auto-sync error: {e}", level="ERROR")
            try:
                # Enforce log retention ~once per day
                self._maybe_cleanup_logs()
            except Exception as e:
                _scheduler_log(f"Log cleanup error: {e}", level="ERROR")
            try:
                # Enforce NeX-Up trailer retention ~once per hour
                self._maybe_cleanup_trailers()
            except Exception as e:
                _scheduler_log(f"Trailer retention cleanup error: {e}", level="ERROR")
            try:
                # Delete removed trailer files once Plex's list has moved on
                self._purge_retired_files()
            except Exception as e:
                _scheduler_log(f"Removed trailer cleanup error: {e}", level="ERROR")
            try:
                # A file in Plex's list was renamed, moved or deleted
                self._check_listed_files()
            except Exception as e:
                _scheduler_log(f"Listed file check error: {e}", level="ERROR")
            # NOTE: automatic preroll-folder scanning runs in its OWN dedicated
            # thread (_run_autoscan_loop), NOT here. The scan walks the disk and
            # may spawn ffmpeg for thumbnails; keeping it off the scheduler loop
            # ensures a slow or failing scan can never block or stop scheduling.
            # Use configurable interval (default 60s, set via SCHEDULER_INTERVAL env var)
            try:
                time.sleep(self._scheduler_check_interval)
            except Exception:
                time.sleep(5)
        # If we ever exit the loop while still "running", something escaped the
        # per-operation guards above. Log loudly so it's diagnosable rather than
        # silently leaving a dead thread.
        if self.running:
            _scheduler_log("Scheduler loop exited unexpectedly while running=True", level="ERROR")

    def _run_autoscan_loop(self):
        """
        Dedicated thread that periodically reconciles the preroll folders so
        files added/removed outside the app are picked up automatically.

        Runs completely separately from the scheduler loop: it wakes every 30s,
        checks the configured interval (Settings → auto_scan_minutes; 0 = off),
        and runs a scan when due. All work is wrapped so a slow or failing scan
        can never affect the scheduler thread. The scan itself spawns ffmpeg for
        thumbnails, which is exactly why it must not live on the scheduler loop.
        """
        # Seed so the first scan waits a full interval (startup already scanned).
        self._last_preroll_scan_time = utcnow()
        _scheduler_log("Auto-scan thread started")
        while self._autoscan_running:
            try:
                # Resolve helpers from the ALREADY-LOADED main module via
                # sys.modules. NEVER do `from backend.main import ...` here: in
                # frozen builds main runs as __main__, so that import RE-EXECUTES
                # the whole module (hitting the uvicorn/single-instance block,
                # which raises SystemExit and silently kills this thread, leaving
                # auto-scan permanently dead). Same approach as the NeX-Up sync.
                import sys as _sys
                _main_mod = _sys.modules.get('backend.main') or _sys.modules.get('__main__')
                get_auto_scan_minutes = getattr(_main_mod, 'get_auto_scan_minutes', None) if _main_mod else None
                scan_preroll_library = getattr(_main_mod, 'scan_preroll_library', None) if _main_mod else None
                if not get_auto_scan_minutes or not scan_preroll_library:
                    raise RuntimeError("auto-scan helpers not found in loaded main module")
                minutes = get_auto_scan_minutes()
                if minutes and minutes > 0:
                    now = utcnow()
                    last = self._last_preroll_scan_time
                    if last is None or (now - last).total_seconds() >= minutes * 60:
                        self._last_preroll_scan_time = now
                        stats = scan_preroll_library()
                        try:
                            added = stats.get("new_prerolls", 0) if stats else 0
                            if added:
                                _scheduler_log(f"Auto-scan: picked up {added} new preroll file(s)")
                        except Exception:
                            pass
            except BaseException as e:
                # Catch BaseException (not just Exception) so a SystemExit raised
                # by a misbehaving import can never tear this daemon thread down.
                _scheduler_log(f"Auto-scan error (scheduler unaffected): {e}", level="ERROR")
            # Poll cadence is fixed at 30s; the configured interval gates actual scans.
            for _ in range(30):
                if not self._autoscan_running:
                    break
                time.sleep(1)

    def _maybe_cleanup_logs(self):
        """Prune logs older than the retention window, at most once every 24h."""
        now = utcnow()
        last = self._last_log_cleanup_time
        if last is not None and (now - last).total_seconds() < 86400:
            return
        self._last_log_cleanup_time = now
        # Resolve from the ALREADY-LOADED main module via sys.modules. Do NOT use
        # `from backend.main import ...`: in frozen builds main runs as __main__,
        # so that import re-executes the module (uvicorn/single-instance block ->
        # SystemExit). Same approach as the auto-scan loop and NeX-Up sync.
        import sys as _sys
        _main_mod = _sys.modules.get('backend.main') or _sys.modules.get('__main__')
        cleanup_old_logs = getattr(_main_mod, 'cleanup_old_logs', None) if _main_mod else None
        if not cleanup_old_logs:
            _scheduler_log("Log retention: cleanup_old_logs not found in loaded modules", level="WARNING")
            return
        deleted = cleanup_old_logs()
        if deleted:
            _scheduler_log(f"Log retention: pruned {deleted} log entries older than retention window")

    def _maybe_cleanup_trailers(self):
        """Delete downloaded NeX-Up trailers older than the retention window
        (nexup_trailer_retention_days; 0 = keep forever). Runs at most hourly.

        Removal is measured from the LATER of download time and release date —
        the same basis the Your Trailers page shows as each trailer's removal
        date — so a trailer for a movie that hasn't released yet is never reaped
        early. This is separate from the library-arrival cleanup in the sync
        (movie now in your library), which is event-based; this is the time-based
        retention the setting promised but never previously enforced.
        """
        now = utcnow()
        last = self._last_trailer_cleanup_time
        if last is not None and (now - last).total_seconds() < 3600:
            return
        self._last_trailer_cleanup_time = now

        db = SessionLocal()
        try:
            made = ensure_trailer_prerolls(db)
            if made:
                _scheduler_log(f"NeX-Up: added {made} downloaded trailer(s) to their trailer category")
        except Exception as exc:
            db.rollback()
            _scheduler_log(f"NeX-Up: could not add trailers to their category: {exc}", level="WARNING")
        finally:
            db.close()

        db = SessionLocal()
        try:
            setting = db.query(models.Setting).first()
            days = getattr(setting, "nexup_trailer_retention_days", 7) if setting else 7
            try:
                days = int(days)
            except Exception:
                days = 7
            if days <= 0:
                return  # 0 = keep forever
            cutoff = now - datetime.timedelta(days=days)
            removed = 0
            expired_paths = []
            for model in (models.ComingSoonTrailer, models.ComingSoonTVTrailer):
                # Anchor retention on the LATER of download time and release date,
                # so a still-upcoming movie's trailer is never reaped before the
                # movie is even out (an early download would otherwise be removed
                # well before its release). A trailer is only old enough to remove
                # once BOTH its download and its release are past the cutoff.
                # Keyed on the download itself (downloaded_at + local_path), not
                # on status == 'downloaded'. Rows created before the status field
                # was set consistently still sit at the model default 'pending'
                # despite having a real file on disk, and matching the string
                # exactly meant those were never reaped. Only an in-flight
                # 'downloading' row is excluded, so a file still being written is
                # never pulled out from under yt-dlp.
                old = db.query(model).filter(
                    or_(model.status == None, model.status != 'downloading'),  # noqa: E711
                    model.downloaded_at != None,  # noqa: E711 (SQLAlchemy NULL check)
                    model.downloaded_at < cutoff,
                    or_(model.release_date == None, model.release_date < cutoff),  # noqa: E711
                ).all()
                for t in old:
                    # The rows go now, so nothing picks the trailer again; a
                    # file Plex's list still holds is kept until the list moves
                    # on (retire_trailer_files). Skipping such trailers instead
                    # kept their rows, so a rotation could pick them again.
                    if t.local_path:
                        expired_paths.append(t.local_path)
                        drop_trailer_prerolls(db, t.local_path)
                    db.delete(t)
                    removed += 1
            if removed:
                db.commit()
                _scheduler_log(f"NeX-Up trailer retention: removed {removed} trailer(s) older than {days} day(s)")
                self.retire_trailer_files(expired_paths, "expired", db=db)
            else:
                # Logged at debug so a pass that reaps nothing is still visible.
                # Previously this job wrote nothing at all when it found nothing,
                # so "is retention even running?" was unanswerable from the logs.
                _scheduler_log(
                    f"NeX-Up trailer retention: nothing past the {days}-day window",
                    level="DEBUG"
                )
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            _scheduler_log(f"Trailer retention cleanup failed: {e}", level="ERROR")
        finally:
            db.close()

    def _check_nexup_auto_sync(self):
        """
        Check if NeX-Up auto-sync should run based on auto_refresh_hours setting.
        Automatically syncs Radarr and Sonarr for new trailers on the configured interval.
        """
        import asyncio
        
        db = SessionLocal()
        try:
            setting = db.query(models.Setting).first()
            if not setting:
                return
            
            # Check if NeX-Up is enabled and auto-refresh is configured
            auto_refresh_hours = getattr(setting, 'nexup_auto_refresh_hours', 24)
            if not auto_refresh_hours or auto_refresh_hours <= 0:
                return  # Auto-sync disabled
            
            # Check if we have storage path configured
            storage_path = getattr(setting, 'nexup_storage_path', None)
            if not storage_path:
                return  # Storage not configured
            
            now = datetime.datetime.now()
            
            # Check if enough time has passed since last auto-sync
            if self._last_nexup_sync_time:
                hours_since_sync = (now - self._last_nexup_sync_time).total_seconds() / 3600
                if hours_since_sync < auto_refresh_hours:
                    return  # Not time yet
            else:
                # First run - check last_sync from database
                last_sync = getattr(setting, 'nexup_last_sync', None)
                if last_sync:
                    hours_since_sync = (now - last_sync).total_seconds() / 3600
                    if hours_since_sync < auto_refresh_hours:
                        self._last_nexup_sync_time = last_sync
                        return  # Not time yet
            
            _scheduler_log(f"NeX-Up auto-sync starting (interval: every {auto_refresh_hours}h)")
            
            # Gather config flags for the async wrapper
            radarr_url = getattr(setting, 'nexup_radarr_url', None)
            radarr_api_key = getattr(setting, 'nexup_radarr_api_key', None)
            nexup_enabled = getattr(setting, 'nexup_enabled', False)
            sonarr_enabled = getattr(setting, 'nexup_sonarr_enabled', False)
            sonarr_url = getattr(setting, 'nexup_sonarr_url', None)
            sonarr_api_key = getattr(setting, 'nexup_sonarr_api_key', None)
            auto_regen = getattr(setting, 'nexup_coming_soon_list_auto_regen', False)
            
            # Resolve _auto_regenerate_coming_soon_list WITHOUT `from backend.main import`
            # In PyInstaller frozen builds, backend.main is loaded as __main__.
            # Doing `from backend.main import X` triggers a FULL re-execution of
            # the module (including uvicorn.run()), which spawns a second server
            # instance that crashes on port 9393 already-in-use.
            # Instead, pull the function from the already-loaded module via sys.modules.
            regen_func = None
            if auto_regen:
                try:
                    import sys as _sys
                    _main_mod = _sys.modules.get('backend.main') or _sys.modules.get('__main__')
                    if _main_mod:
                        regen_func = getattr(_main_mod, '_auto_regenerate_coming_soon_list', None)
                    if regen_func is None:
                        _scheduler_log("NeX-Up auto-sync: _auto_regenerate_coming_soon_list not found in loaded modules", level="WARNING")
                except Exception as e:
                    _scheduler_log(f"NeX-Up auto-sync: Could not resolve regen function: {e}", level="ERROR")
            
            # Run ALL async operations (sync + regen) inside a SINGLE asyncio.run()
            # to avoid Windows ProactorEventLoop issues when creating/destroying
            # multiple event loops in the same thread.
            asyncio.run(self._do_nexup_async_work(
                db, setting,
                nexup_enabled, radarr_url, radarr_api_key,
                sonarr_enabled, sonarr_url, sonarr_api_key,
                regen_func
            ))
            
            # Update last sync time
            self._last_nexup_sync_time = now
            _scheduler_log(f"NeX-Up auto-sync completed. Next sync in {auto_refresh_hours}h")
            
        except Exception as e:
            _scheduler_log(f"NeX-Up auto-sync error: {e}", level="ERROR")
        finally:
            db.close()

    async def _do_nexup_async_work(self, db, setting,
                                    nexup_enabled, radarr_url, radarr_api_key,
                                    sonarr_enabled, sonarr_url, sonarr_api_key,
                                    regen_func):
        """
        Run all NeX-Up async operations (Radarr sync, Sonarr sync, Coming Soon
        regen) inside a SINGLE event loop. This avoids Windows ProactorEventLoop
        issues that occur when creating/destroying multiple event loops in the
        same thread — which caused the Coming Soon regeneration to silently hang.

        regen_func: The _auto_regenerate_coming_soon_list coroutine function,
                    pre-imported by the synchronous caller to avoid triggering
                    module re-execution inside the running event loop.
        """
        # 1) Radarr sync
        if nexup_enabled and radarr_url and radarr_api_key:
            try:
                _scheduler_log("NeX-Up auto-sync: Syncing Radarr movie trailers...")
                await self._sync_radarr_trailers(db, setting)
            except Exception as e:
                _scheduler_log(f"NeX-Up auto-sync: Radarr sync error: {e}", level="ERROR")

        # 2) Sonarr sync
        if sonarr_enabled and sonarr_url and sonarr_api_key:
            try:
                _scheduler_log("NeX-Up auto-sync: Syncing Sonarr TV trailers...")
                await self._sync_sonarr_trailers(db, setting)
            except Exception as e:
                _scheduler_log(f"NeX-Up auto-sync: Sonarr sync error: {e}", level="ERROR")

        # 3) Coming Soon List regeneration
        if regen_func is not None:
            try:
                _scheduler_log("NeX-Up auto-sync: Regenerating Coming Soon List videos...")
                # Use a fresh DB session — the original may be stale after
                # the Radarr/Sonarr syncs consumed it across event-loop boundaries.
                regen_db = SessionLocal()
                try:
                    await regen_func(regen_db)
                    _scheduler_log("NeX-Up auto-sync: Coming Soon List regeneration completed")
                finally:
                    regen_db.close()
            except Exception as e:
                _scheduler_log(f"NeX-Up auto-sync: Coming Soon List regeneration error: {e}", level="ERROR")
                import traceback
                _scheduler_log(f"NeX-Up auto-sync: Traceback: {traceback.format_exc()}", level="ERROR")

        # 4) Library Trailers (their own settings; skipped when turned off)
        try:
            from backend import library_trailers
            if library_trailers.load_config(setting)["enabled"]:
                _scheduler_log("NeX-Up auto-sync: Syncing Library Trailers...")
                lib_db = SessionLocal()
                try:
                    outcome = await library_trailers.run_sync(lib_db)
                    _scheduler_log(f"NeX-Up auto-sync: Library Trailers {outcome}")
                finally:
                    lib_db.close()
        except Exception as e:
            _scheduler_log(f"NeX-Up auto-sync: Library Trailers skipped: {e}", level="WARNING")

    def _regenerate_coming_soon_lists(self, db: Session, setting):
        """Regenerate Coming Soon List videos after sync"""
        from pathlib import Path
        from backend.dynamic_preroll import DynamicPrerollGenerator, resolve_render_settings, resolve_font_selection
        import datetime
        
        storage_path = getattr(setting, 'nexup_storage_path', None)
        if not storage_path:
            return
        
        layout = getattr(setting, 'nexup_coming_soon_list_layout', 'grid')
        source = getattr(setting, 'nexup_coming_soon_list_source', 'both')
        duration = getattr(setting, 'nexup_coming_soon_list_duration', 10) or 10
        max_items = getattr(setting, 'nexup_coming_soon_list_max_items', 8) or 8
        server_name = getattr(setting, 'nexup_dynamic_preroll_server_name', None) or \
                      getattr(setting, 'plex_server_name', None) or "Your Server"
        include_audio = getattr(setting, 'nexup_coming_soon_list_include_audio', False)
        custom_audio_path = getattr(setting, 'nexup_coming_soon_list_custom_audio_path', None)
        custom_logo_path = getattr(setting, 'nexup_coming_soon_list_custom_logo_path', None)
        logo_mode = getattr(setting, 'nexup_coming_soon_list_logo_mode', 'watermark')
        bg_color = getattr(setting, 'nexup_coming_soon_list_bg_color', '#141428') or '#141428'
        text_color = getattr(setting, 'nexup_coming_soon_list_text_color', '#ffffff') or '#ffffff'
        accent_color = getattr(setting, 'nexup_coming_soon_list_accent_color', '#00d4ff') or '#00d4ff'
        render = resolve_render_settings(
            getattr(setting, 'nexup_coming_soon_list_resolution', '1080'),
            getattr(setting, 'nexup_coming_soon_list_frame_rate', 30),
            getattr(setting, 'nexup_coming_soon_list_render_quality', 'balanced'),
        )
        
        # Get items from downloaded trailers
        items = []
        now = datetime.datetime.now()
        
        if source in ["movies", "both"]:
            movie_trailers = db.query(models.ComingSoonTrailer).filter(
                models.ComingSoonTrailer.status == 'downloaded',
                models.ComingSoonTrailer.is_enabled == True,
                models.ComingSoonTrailer.release_date >= now
            ).order_by(models.ComingSoonTrailer.release_date.asc()).all()
            
            for t in movie_trailers:
                items.append({
                    'title': t.title,
                    'release_date': t.release_date.isoformat() if t.release_date else '',
                    'poster_url': t.poster_url,
                    'type': 'movie'
                })
        
        if source in ["shows", "both"]:
            tv_trailers = db.query(models.ComingSoonTVTrailer).filter(
                models.ComingSoonTVTrailer.status == 'downloaded',
                models.ComingSoonTVTrailer.is_enabled == True,
                models.ComingSoonTVTrailer.release_date >= now
            ).order_by(models.ComingSoonTVTrailer.release_date.asc()).all()
            
            for t in tv_trailers:
                title = t.title
                if t.season_number and t.season_number > 1:
                    title = f"{title} (S{t.season_number})"
                items.append({
                    'title': title,
                    'release_date': t.release_date.isoformat() if t.release_date else '',
                    'poster_url': t.poster_url,
                    'type': 'show'
                })
        
        if not items:
            _scheduler_log("NeX-Up auto-regen: No downloaded trailers found, skipping Coming Soon List generation")
            return
        
        items.sort(key=lambda x: x.get('release_date') or '9999-12-31')
        
        output_dir = Path(storage_path) / "dynamic_prerolls"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        generator = DynamicPrerollGenerator(str(output_dir))
        # Honor the chosen typeface here too: this is the headless path that
        # rebuilds the list after a sync, with no browser to fall back on.
        try:
            _storage = getattr(setting, 'nexup_storage_path', None)
            _font = resolve_font_selection(
                getattr(setting, 'nexup_coming_soon_list_font_family', None),
                os.path.join(_storage, 'fonts') if _storage else None,
            )
            if _font:
                generator.set_font_override(_font)
        except Exception as e:
            _scheduler_log(f"Could not apply Coming Soon font choice: {e}", level="WARNING")
        if not generator.check_ffmpeg_available():
            _scheduler_log("NeX-Up auto-regen: FFmpeg not found, skipping Coming Soon List generation", level="ERROR")
            return
        
        layouts_to_generate = ['grid', 'list'] if layout == 'both' else [layout]
        
        for l in layouts_to_generate:
            try:
                output_filename = f"coming_soon_{l}.mp4"
                output_path = generator.generate_coming_soon_list(
                    items=items,
                    server_name=server_name,
                    duration=float(duration),
                    output_filename=output_filename,
                    layout=l,
                    bg_color=bg_color.replace('#', '0x'),
                    text_color=text_color.replace('#', '0x'),
                    accent_color=accent_color.replace('#', '0x'),
                    max_items=max_items,
                    include_audio=include_audio,
                    custom_audio_path=custom_audio_path,
                    custom_logo_path=custom_logo_path,
                    logo_mode=logo_mode,
                    width=render['width'],
                    height=render['height'],
                    frame_rate=render['frame_rate'],
                    video_preset=render['preset'],
                    video_crf=render['crf'],
                    audio_bitrate=render['audio_bitrate'],
                )
                if output_path:
                    _scheduler_log(f"NeX-Up auto-regen: Generated {output_filename}")
                    # Register to category
                    self._register_coming_soon_list_to_category(db, Path(output_path), l)
            except Exception as e:
                _scheduler_log(f"NeX-Up auto-regen: Error generating {l} layout: {e}", level="ERROR")

    def _register_coming_soon_list_to_category(self, db: Session, output_path, layout: str):
        """Register a Coming Soon List video to the Coming Soon Lists system category"""
        try:
            category = db.query(models.Category).filter(
                models.Category.name == "Coming Soon Lists"
            ).first()
            
            if not category:
                category = models.Category(
                    name="Coming Soon Lists",
                    description="Generated Coming Soon list videos showing upcoming releases. Managed by NeX-Up.",
                    plex_mode="shuffle",
                    apply_to_plex=False,
                    is_system=True
                )
                db.add(category)
                db.commit()
                db.refresh(category)
                _scheduler_log("Created Coming Soon Lists system category")
            
            existing = db.query(models.Preroll).filter(
                models.Preroll.path == str(output_path)
            ).first()
            
            if existing:
                existing.category_id = category.id
                db.commit()
            else:
                display_name = f"Coming Soon List ({layout.title()})"
                new_preroll = models.Preroll(
                    filename=output_path.name,
                    path=str(output_path),
                    display_name=display_name,
                    category_id=category.id,
                    thumbnail="",
                    tags="[]",
                    managed=False
                )
                db.add(new_preroll)
                db.commit()
                _scheduler_log(f"Registered Coming Soon List to category: {output_path.name}")
        except Exception as e:
            _scheduler_log(f"Error registering Coming Soon List to category: {e}", level="ERROR")

    async def _sync_radarr_trailers(self, db: Session, setting):
        """Sync trailers from Radarr (called by auto-sync). Follows the same
        settings as the Sync button (main.sync_nexup), through trailer_upkeep:
        it used to ignore Include unmonitored movies, the release date
        preference, the storage limit and trailers whose file was deleted."""
        import os
        from pathlib import Path
        from backend.radarr_connector import TrailerDownloader
        from backend import radarr_servers, trailer_upkeep

        def note(message):
            _scheduler_log(f"NeX-Up auto-sync: {message}")

        storage_path = setting.nexup_storage_path
        quality = getattr(setting, 'nexup_quality', '1080') or '1080'
        max_duration = getattr(setting, 'nexup_max_trailer_duration', 180) or 0
        
        # Debug: Log storage path and cookie file status
        cookies_file = Path(storage_path) / 'youtube_cookies.txt' if storage_path else None
        _scheduler_log(f"NeX-Up sync: storage_path={storage_path}")
        _scheduler_log(f"NeX-Up sync: cookies_file={cookies_file} (exists={cookies_file.exists() if cookies_file else False})")
        
        from backend import trailer_language
        downloader = TrailerDownloader(storage_path, quality, max_duration=max_duration,
                                       **trailer_language.downloader_options(setting))
        
        days_ahead = getattr(setting, 'nexup_days_ahead', 90) or 90
        max_trailers = trailer_upkeep.max_trailers(setting)
        download_delay = trailer_upkeep.download_delay(setting)
        options = trailer_upkeep.movie_options(setting)

        # Get upcoming movies from every Radarr (one entry per movie)
        library = await radarr_servers.fetch_library(db, setting)
        for failed in library.failed:
            _scheduler_log(f"NeX-Up auto-sync: Could not read {failed['name']}, its movies are skipped this time: {failed['error']}", level="WARNING")
        all_movies = library.movies
        radarr_servers.rehome(db, models.ComingSoonTrailer, library)
        from backend.trailer_filters import refresh_trailer_ratings
        refresh_trailer_ratings(db, models.ComingSoonTrailer, all_movies, "radarr_movie_id", "id")
        # Release dates move; retention counts from the one Radarr has now.
        trailer_upkeep.refresh_movie_dates(db.query(models.ComingSoonTrailer).all(), {m['id']: m for m in all_movies},
                                           options['release_date_preference'], log=note)
        db.commit()

        # A trailer whose file was deleted loses its record, so it can be
        # downloaded again (the Sync button always did this).
        if trailer_upkeep.drop_orphans(db, db.query(models.ComingSoonTrailer).all(), drop_trailer_prerolls, log=note):
            db.commit()

        upcoming = library.parser().parse_upcoming_from_raw(all_movies, days_ahead, **options) if library.connected else []

        # Get existing trailer IDs
        existing_ids = {t.radarr_movie_id for t in db.query(models.ComingSoonTrailer).all()}

        # A downloaded movie's trailer stays for Days visible days after the
        # movie arrives, then goes, as in the manual sync (available_now.py);
        # this used to remove it at the first auto-sync after the download.
        # The file may be in Plex's list right now; retire_trailer_files keeps
        # it until the list moves on.
        available_days = available_now.days_visible(setting)
        downloaded_movies = {m['id'] for m in all_movies if m.get('hasFile', False)}
        arrived_paths = []
        past_window = available_now.movie_trailers_past_window(
            db.query(models.ComingSoonTrailer).all(),
            reported_ids={m['id'] for m in all_movies},
            downloaded_ids=downloaded_movies,
            available_days=available_days,
            now=utcnow(),
            on_arrival=lambda t: _scheduler_log(
                f"NeX-Up: '{t.title}' is downloaded; its trailer stays {available_days} more day(s) (Available Now!)"),
            complete=not library.failed,
        )
        for trailer in past_window:
            if trailer.local_path:
                arrived_paths.append(trailer.local_path)
                drop_trailer_prerolls(db, trailer.local_path)
            db.delete(trailer)
            _scheduler_log(f"NeX-Up: Expired trailer for downloaded movie '{trailer.title}' (past {available_days}-day grace period)")
        db.commit()
        if arrived_paths:
            self.retire_trailer_files(arrived_paths, "arrived", db=db)

        # Leftovers of an interrupted download count toward storage.
        try:
            swept = downloader.cleanup_partial_downloads()
            if swept:
                note(f"cleared {swept} stale download leftover(s)")
        except Exception as exc:
            note(f"leftover cleanup skipped ({exc})")

        # Download new trailers
        current_count = db.query(models.ComingSoonTrailer).count()
        downloaded = 0

        for movie in upcoming:
            if max_trailers > 0 and current_count >= max_trailers:
                break
            if movie['radarr_id'] in existing_ids:
                continue
            if not movie.get('trailer_url'):
                continue
            full = trailer_upkeep.storage_full(downloader, setting)
            if full:
                note(f"{full}; no more trailers this time")
                break

            import time
            if downloaded > 0:
                time.sleep(download_delay)
            
            result = await downloader.download_trailer(
                url=movie.get('trailer_url', ''),
                title=movie['title'],
                tmdb_id=movie.get('tmdb_id'),
                year=movie.get('year')
            )
            
            if result and result.get('path'):
                # Create trailer record
                new_trailer = models.ComingSoonTrailer(
                    radarr_movie_id=movie['radarr_id'],
                    tmdb_id=movie.get('tmdb_id'),
                    imdb_id=movie.get('imdb_id'),
                    title=movie['title'],
                    year=movie.get('year'),
                    certification=movie.get('certification'),
                    genres=genre_json(movie.get('genres')),
                    overview=movie.get('overview', ''),
                    release_date=datetime.datetime.strptime(movie['release_date'], '%Y-%m-%d').date() if movie.get('release_date') else None,
                    release_type=movie.get('release_type'),
                    trailer_url=result.get('source_url') or movie.get('trailer_url', ''),
                    local_path=result['path'],
                    downloaded_at=utcnow(),
                    file_size_mb=result.get('size_mb'),
                    duration_seconds=result.get('duration'),
                    resolution=result.get('resolution', ''),
                    # Poster and fanart are what the generated "Coming Soon"
                    # list slide draws; without them an auto-synced trailer
                    # rendered as a blank tile next to the manually synced ones.
                    poster_url=movie.get('poster_url'),
                    fanart_url=movie.get('fanart_url'),
                    # Every NeX-Up consumer keys on this exact string, including
                    # eligible_nexup_trailers() above, so a row left at the model
                    # default 'pending' is invisible to trailer blocks even with
                    # a playable file on disk. Set inside the branch that has
                    # already proved the download, matching the manual and
                    # full-sync paths in main.py.
                    status='downloaded',
                    is_enabled=True,
                    monitored=movie.get('monitored', True),
                    play_count=0
                )
                db.add(new_trailer)
                db.commit()
                
                # Create preroll
                self._create_preroll_for_trailer(db, new_trailer, setting, is_tv=False)
                
                downloaded += 1
                current_count += 1
                _scheduler_log(f"NeX-Up auto-sync: Downloaded trailer for '{movie['title']}'")
            else:
                reason = str(result.get('message', '')) if isinstance(result, dict) else ''
                _scheduler_log(f"NeX-Up auto-sync: No trailer saved for '{movie['title']}' - {reason or 'download failed'}")
        
        # Update last sync time (use local time for display)
        setting.nexup_last_sync = datetime.datetime.now()
        db.commit()
        
        _scheduler_log(f"NeX-Up Radarr auto-sync: Downloaded {downloaded} new movie trailers")
        try:
            made = ensure_trailer_prerolls(db)
            if made:
                _scheduler_log(f"NeX-Up: added {made} downloaded trailer(s) to their trailer category")
        except Exception as exc:
            db.rollback()
            _scheduler_log(f"NeX-Up: could not add trailers to their category: {exc}", level="WARNING")

    async def _sync_sonarr_trailers(self, db: Session, setting):
        """Sync trailers from Sonarr (called by auto-sync). Removes TV trailers
        by the same rules as the Sync button (main.sync_sonarr_trailers)."""
        import os
        from pathlib import Path
        from backend.radarr_connector import TrailerDownloader
        from backend.sonarr_connector import SonarrConnector
        from backend import sonarr_servers, trailer_upkeep

        storage_path = setting.nexup_storage_path
        quality = getattr(setting, 'nexup_quality', '1080') or '1080'
        max_duration = getattr(setting, 'nexup_max_trailer_duration', 180) or 0
        
        # Debug: Log storage path and cookie file status
        cookies_file = Path(storage_path) / 'youtube_cookies.txt' if storage_path else None
        _scheduler_log(f"NeX-Up Sonarr sync: storage_path={storage_path}")
        _scheduler_log(f"NeX-Up Sonarr sync: cookies_file={cookies_file} (exists={cookies_file.exists() if cookies_file else False})")
        
        downloader = TrailerDownloader(storage_path, quality, max_duration=max_duration)

        days_ahead = getattr(setting, 'nexup_days_ahead', 90) or 90
        max_trailers = trailer_upkeep.max_trailers(setting)
        download_delay = trailer_upkeep.download_delay(setting)

        # ========================================
        # CLEANUP: Expire trailers for aired shows
        # ========================================
        _scheduler_log("NeX-Up Sonarr auto-sync: Checking for expired TV trailers...")

        # Get all series from every Sonarr to check download status (one entry
        # per show; a season counts once any of them has episodes), and their
        # calendars for current premiere dates
        library = await sonarr_servers.fetch_library(db, setting, calendar=SonarrConnector.calendar_window(days_ahead))
        for failed in library.failed:
            _scheduler_log(f"NeX-Up Sonarr auto-sync: Could not read {failed['name']}, its shows are skipped this time: {failed['error']}", level="WARNING")
        all_series = library.series
        sonarr_servers.rehome(db, library)
        from backend.trailer_filters import refresh_trailer_ratings
        refresh_trailer_ratings(db, models.ComingSoonTVTrailer, all_series, "sonarr_series_id", "id")
        # A premiere that moved is removed by its new date, not the stored one.
        trailer_upkeep.refresh_show_dates(db.query(models.ComingSoonTVTrailer).all(), library.premieres(True),
                                          log=lambda message: _scheduler_log(f"NeX-Up Sonarr auto-sync: {message}"))
        db.commit()
        
        # Build a map of series_id -> {season_number: episodeFileCount}
        series_download_status = {}
        for series in all_series:
            series_id = series.get('id')
            series_download_status[series_id] = {
                'title': series.get('title', 'Unknown'),
                'seasons': {}
            }
            for season in series.get('seasons', []):
                season_num = season.get('seasonNumber', 0)
                stats = season.get('statistics', {})
                series_download_status[series_id]['seasons'][season_num] = stats.get('episodeFileCount', 0)
        
        # Get existing trailers and check for expired ones
        existing_trailers = db.query(models.ComingSoonTVTrailer).filter(
            models.ComingSoonTVTrailer.status == 'downloaded'
        ).all()
        
        today = datetime.datetime.now().date()
        now = utcnow()
        # Kept Days visible days after the premiere, as the Sync button does
        # (this used a fixed 5 days).
        available_days = available_now.days_visible(setting)
        expired_count = 0
        expired_paths = []

        for trailer in existing_trailers:
            should_expire = False
            expire_reason = ""

            # Check 1: Has Sonarr had episodes of this season for longer than
            # Days visible? Counted from when a sync first saw them, as in the
            # manual sync; this used to expire the trailer at once.
            series_info = series_download_status.get(trailer.sonarr_series_id)
            if series_info:
                season_file_count = series_info['seasons'].get(trailer.season_number, 0)
                if available_now.track_arrival(trailer, season_file_count > 0, now, clear=not library.failed):
                    _scheduler_log(f"NeX-Up Sonarr auto-sync: '{trailer.title}' S{trailer.season_number} is downloaded; its trailer stays {available_days} more day(s)")
                if season_file_count > 0 and available_now.trailer_window_passed(trailer, available_days, now):
                    should_expire = True
                    expire_reason = f"Season has {season_file_count} episode(s) downloaded, past {available_days}-day grace period"
            
            # Check 2: Has the release date passed by more than Days visible?
            if not should_expire and trailer.release_date:
                release_date = trailer.release_date.date() if hasattr(trailer.release_date, 'date') else trailer.release_date
                days_since_release = (today - release_date).days
                if days_since_release > available_days:
                    should_expire = True
                    expire_reason = f"Aired {days_since_release} days ago (grace period: {available_days} days)"
            
            if should_expire:
                _scheduler_log(f"NeX-Up Sonarr auto-sync: Expiring trailer for '{trailer.title}' S{trailer.season_number} - {expire_reason}")

                # The file goes after the rows (retire_trailer_files), kept
                # while Plex's list still has it.
                if trailer.local_path:
                    expired_paths.append(trailer.local_path)
                    drop_trailer_prerolls(db, trailer.local_path)

                db.delete(trailer)
                expired_count += 1

        db.commit()  # arrivals noted above, and the expired rows
        if expired_count > 0:
            _scheduler_log(f"NeX-Up Sonarr auto-sync: Expired {expired_count} TV trailers")
            self.retire_trailer_files(expired_paths, "expired", db=db)
        
        # ========================================
        # DOWNLOAD: Get new trailers
        # ========================================
        
        # Get upcoming shows
        upcoming = library.parser().upcoming_shows_from_series(all_series, days_ahead) if library.connected else []
        
        # Get existing trailer IDs (re-fetch after cleanup)
        existing_ids = {t.sonarr_series_id for t in db.query(models.ComingSoonTVTrailer).all()}

        # Download new trailers (Maximum stored trailers counts the TV trailers
        # already stored, as the Sync button now does)
        current_count = db.query(models.ComingSoonTVTrailer).filter(
            models.ComingSoonTVTrailer.status == 'downloaded').count()
        downloaded = 0

        for show in upcoming:
            if max_trailers > 0 and current_count >= max_trailers:
                break
            if show['sonarr_id'] in existing_ids:
                continue
            if not show.get('trailer_url'):
                continue
            full = trailer_upkeep.storage_full(downloader, setting)
            if full:
                _scheduler_log(f"NeX-Up Sonarr auto-sync: {full}; no more trailers this time")
                break

            import time
            if downloaded > 0:
                time.sleep(download_delay)
            
            result = await downloader.download_trailer(
                url=show.get('trailer_url', ''),
                title=show['title'],
                tvdb_id=show.get('tvdb_id')
            )
            
            if result and result.get('path'):
                # Create TV trailer record
                new_trailer = models.ComingSoonTVTrailer(
                    sonarr_series_id=show['sonarr_id'],
                    tvdb_id=show.get('tvdb_id'),
                    imdb_id=show.get('imdb_id'),
                    title=show['title'],
                    year=show.get('year'),
                    season_number=show.get('season_number'),
                    certification=show.get('certification'),
                    genres=genre_json(show.get('genres')),
                    overview=show.get('overview', ''),
                    network=show.get('network'),
                    release_date=datetime.datetime.strptime(show['release_date'], '%Y-%m-%d').date() if show.get('release_date') else None,
                    release_type=show.get('release_type'),
                    trailer_url=show.get('trailer_url', ''),
                    local_path=result['path'],
                    downloaded_at=utcnow(),
                    file_size_mb=result.get('size_mb'),
                    duration_seconds=result.get('duration'),
                    resolution=result.get('resolution', ''),
                    poster_url=show.get('poster_url'),
                    fanart_url=show.get('fanart_url'),
                    # Same omission as the Radarr path above: without this the
                    # row stays 'pending' and no trailer block will ever pick
                    # it, and the aired-show expiry pass earlier in this
                    # function only queries status == 'downloaded', so a
                    # pending row would also never be reaped after it aired.
                    status='downloaded',
                    is_enabled=True,
                    monitored=show.get('monitored', True),
                    play_count=0
                )
                db.add(new_trailer)
                db.commit()
                
                # Create preroll
                self._create_preroll_for_trailer(db, new_trailer, setting, is_tv=True)
                
                downloaded += 1
                current_count += 1
                _scheduler_log(f"NeX-Up auto-sync: Downloaded trailer for TV show '{show['title']}'")
            else:
                reason = str(result.get('message', '')) if isinstance(result, dict) else ''
                _scheduler_log(f"NeX-Up auto-sync: No trailer saved for TV show '{show['title']}' - {reason or 'download failed'}")

        # Update last sync time (use local time for display)
        setting.nexup_last_sonarr_sync = datetime.datetime.now()
        db.commit()
        
        _scheduler_log(f"NeX-Up Sonarr auto-sync: Downloaded {downloaded} new TV trailers")
        try:
            made = ensure_trailer_prerolls(db)
            if made:
                _scheduler_log(f"NeX-Up: added {made} downloaded trailer(s) to their trailer category")
        except Exception as exc:
            db.rollback()
            _scheduler_log(f"NeX-Up: could not add trailers to their category: {exc}", level="WARNING")

    def _create_preroll_for_trailer(self, db: Session, trailer, setting, is_tv: bool = False):
        """Create a preroll entry for a downloaded trailer"""
        import os
        
        if is_tv:
            category_id = getattr(setting, 'nexup_tv_category_id', None)
        else:
            category_id = getattr(setting, 'nexup_category_id', None)
        
        if not category_id:
            return
        
        # Check if preroll already exists
        existing = db.query(models.Preroll).filter(
            models.Preroll.path == trailer.local_path
        ).first()
        
        if existing:
            return
        
        # Create preroll
        filename = os.path.basename(trailer.local_path)
        new_preroll = models.Preroll(
            filename=filename,
            display_name=f"[Trailer] {trailer.title}",
            path=trailer.local_path,
            category_id=category_id,
            description=f"Coming soon trailer for {trailer.title}" + (f" ({trailer.year})" if trailer.year else ""),
            duration=trailer.duration_seconds,
            file_size=trailer.file_size_mb * 1024 * 1024 if trailer.file_size_mb else None,
            managed=True
        )
        db.add(new_preroll)
        db.commit()

    def _apply_preroll_to_jellyfin_api(self, category_id: int, db: Session) -> bool:
        """
        Apply prerolls to Jellyfin using the Jellyfin REST API (metadata intro points).
        Works with Docker and remote Jellyfin instances.
        
        This method:
        1. Gets all prerolls for the category
        2. Calculates intro durations from preroll file lengths
        3. Updates matching series/movies with intro timestamps via Jellyfin API
        
        Returns True if successful, False otherwise.
        """
        try:
            setting = db.query(models.Setting).first()
            if not setting or not getattr(setting, "jellyfin_url", None):
                _scheduler_log("Jellyfin not configured (missing URL); cannot apply prerolls", level="WARNING")
                return False
            
            jellyfin_url = setting.jellyfin_url.rstrip("/")
            jellyfin_api_key = getattr(setting, "jellyfin_api_key", None)
            
            if not jellyfin_api_key:
                _scheduler_log("Jellyfin API key not configured; cannot apply prerolls", level="WARNING")
                return False
            
            # Get prerolls for this category via the canonical helper (handles m2m
            # union, the enabled filter, and the distinct() in one place).
            prerolls = prerolls_for_category_query(db, category_id).all()
            
            if not prerolls:
                _scheduler_log(f"No prerolls found for category_id={category_id}; cannot apply to Jellyfin", level="WARNING")
                return False
            
            # Calculate total intro duration (sum of all preroll lengths in ticks)
            # Jellyfin uses ticks (100-nanosecond intervals), so 10,000,000 ticks = 1 second
            total_intro_seconds = 0
            for preroll in prerolls:
                try:
                    if os.path.exists(preroll.path):
                        # Try to get video duration using ffprobe or similar
                        # For now, use a reasonable default or file mod time as proxy
                        total_intro_seconds += getattr(preroll, 'duration_seconds', 60)
                except Exception:
                    total_intro_seconds += 60  # Default 60 seconds per preroll
            
            if total_intro_seconds <= 0:
                total_intro_seconds = 60 * len(prerolls)  # 60 seconds per preroll default
            
            # Convert seconds to Jellyfin ticks (10,000,000 ticks per second)
            intro_ticks_end = int(total_intro_seconds * 10_000_000)
            
            _scheduler_log(f"Preparing to apply {len(prerolls)} prerolls to Jellyfin (total {total_intro_seconds}s intro)…")
            
            # Get category name for search/matching
            category = db.query(models.Category).filter(models.Category.id == category_id).first()
            category_name = category.name if category else f"Category_{category_id}"
            
            # Initialize Jellyfin connector
            connector = JellyfinConnector(jellyfin_url, jellyfin_api_key)
            
            # Search for items matching category name (simplified approach)
            # In production, you'd want more sophisticated matching logic
            search_results = connector.search_items_by_name(category_name) or []
            
            applied_count = 0
            for item in search_results:
                try:
                    item_id = item.get("Id")
                    item_name = item.get("Name", "Unknown")
                    
                    if not item_id:
                        continue
                    
                    # Set intro timestamps for this item
                    intro_data = {
                        "IntroStartTicks": 0,
                        "IntroEndTicks": intro_ticks_end
                    }
                    
                    if connector.set_item_intros(item_id, intro_data):
                        applied_count += 1
                        _scheduler_verbose(f"  Applied intro to: {item_name}")
                    else:
                        _scheduler_log(f"  Failed to apply intro to: {item_name}", level="ERROR")
                
                except Exception as e:
                    _scheduler_log(f"  Error applying to item: {e}", level="ERROR")
                    continue
            
            _scheduler_log(f"Successfully applied prerolls to {applied_count}/{len(search_results)} Jellyfin items.")
            return applied_count > 0
        
        except Exception as e:
            _scheduler_log(f"SCHEDULER: Error applying prerolls to Jellyfin: {e}", level="ERROR")
            return False

    def _plex_active_session_count(self, setting) -> Optional[int]:
        """How many things Plex is playing right now, or None if we can't tell.

        Cached briefly: a single scheduler tick can ask this several times and
        there is no value in hitting the server once per apply path.
        """
        now = datetime.datetime.now()
        cached_at = self._session_probe_at
        if cached_at is not None and (now - cached_at).total_seconds() < self._session_probe_ttl_seconds:
            return self._session_probe_count

        count = None
        blocking = None
        try:
            plex_url = getattr(setting, "plex_url", None)
            token = getattr(setting, "plex_token", None)
            if plex_url and token:
                connector = PlexConnector(plex_url, token)
                headers = connector.headers or {"X-Plex-Token": token}
                response = requests.get(
                    f"{str(plex_url).rstrip('/')}/status/sessions",
                    headers=headers, timeout=6,
                    verify=getattr(connector, "_verify", True),
                )
                if getattr(response, "status_code", 0) == 200 and response.content:
                    import xml.etree.ElementTree as ET
                    root = ET.fromstring(response.content)
                    # MediaContainer@size is authoritative; fall back to counting
                    # child elements if the attribute is missing.
                    size = root.get("size")
                    count = int(size) if size is not None else len(list(root))
                    blocking = self._count_sessions_in_preroll_window(root, now)
        except Exception as exc:
            _scheduler_verbose(f"Session probe failed: {exc}")
            count = None
            blocking = None

        self._session_probe_at = now
        self._session_probe_count = count
        self._session_probe_blocking = blocking
        return count

    def _count_sessions_in_preroll_window(self, root, now) -> int:
        """Sessions that may still be playing their prerolls.

        Plex only plays prerolls before video, so music and photo sessions never
        count. A video session counts until NeXroll has seen it for
        ``_preroll_window_seconds``, longer than any preroll-and-trailer run, so
        a movie well under way no longer holds up a rotation. How Plex shows a
        preroll in /status/sessions doesn't matter here: whether the preroll is
        its own session or the movie's, it is within the window.

        NeXroll only probes when it has a change to make, so "first seen" is
        not "started": a movie an hour in when a schedule changes would still
        hold the change for the whole window. A movie or episode whose position
        has moved on between two probes is playing the item itself, so its
        prerolls are over and it stops counting straight away. Prerolls and
        trailers show up as clips, and a resumed movie sits still while
        anything plays before it, so neither looks like progress.

        Each preroll, trailer and the movie is its own item with its own
        sessionKey, but they share the playback's Session id, so sessions are
        tracked by that id. Between items Plex reports nothing for a moment
        (about 2 s on JB's Plex for iOS, October 12). A probe that landed in
        that gap saw nothing playing, rewrote the list, and Plex stopped on the
        next trailer. A session that vanishes while still in its prerolls
        therefore keeps counting for ``_PLAYBACK_GAP_GRACE_SECONDS``.
        """
        seen = {}
        progress = {}
        for element in list(root):
            if element.tag in ("Track", "Photo"):
                continue
            session = element.find("Session")
            player = element.find("Player")
            key = ((session.get("id") if session is not None else None)
                   or element.get("sessionKey")
                   or f"{element.get('ratingKey')}:{player.get('machineIdentifier') if player is not None else ''}")
            previous = self._session_progress.get(key)
            entry = self._session_progress_entry(key, element)
            first = self._session_first_seen.get(key, now)
            # The same client moving on from an item it was already playing
            # (the movie it watched, then the next one's prerolls) has started
            # a new playback, with a new window.
            if (previous and previous.get("past_prerolls")
                    and previous.get("rating_key") != entry["rating_key"]):
                first = now
            entry["last_seen"] = now
            seen[key] = first
            progress[key] = entry
        blocking = sum(1 for key, first in seen.items()
                       if (now - first).total_seconds() < self._preroll_window_seconds
                       and not progress[key]["past_prerolls"])
        # Sessions missing from this probe: one that was still in its prerolls
        # is most likely between two items, so it keeps holding writes for a
        # short grace. Anything else has ended and is forgotten, so a reused
        # key starts a new window.
        for key, entry in self._session_progress.items():
            if key in seen or entry.get("past_prerolls"):
                continue
            first = self._session_first_seen.get(key)
            last = entry.get("last_seen")
            if first is None or last is None:
                continue
            if ((now - last).total_seconds() < self._PLAYBACK_GAP_GRACE_SECONDS
                    and (now - first).total_seconds() < self._preroll_window_seconds):
                seen[key] = first
                progress[key] = entry
                blocking += 1
        self._session_first_seen = seen
        self._session_progress = progress
        return blocking

    # How long a session that was still in its prerolls keeps counting after
    # Plex stops reporting it: longer than the gap between two prerolls, short
    # enough that a playback stopped during its prerolls doesn't hold writes long.
    _PLAYBACK_GAP_GRACE_SECONDS = 90

    # Position must move by at least this much between probes to count as
    # playing; Plex's reported viewOffset can wobble by a frame or two.
    _MIN_PROGRESS_MS = 1000

    def _session_progress_entry(self, key, element) -> dict:
        """Where one video session is now, and whether it is past its prerolls."""
        rating_key = element.get("ratingKey")
        try:
            offset = int(element.get("viewOffset")) if element.get("viewOffset") is not None else None
        except (TypeError, ValueError):
            offset = None
        main_item = element.get("type") in ("movie", "episode")
        previous = self._session_progress.get(key)
        past = False
        if previous and previous.get("rating_key") == rating_key:
            past = previous.get("past_prerolls", False)
            before = previous.get("offset")
            if (not past and main_item and offset is not None and before is not None
                    and offset - before >= self._MIN_PROGRESS_MS):
                past = True
        return {"rating_key": rating_key, "offset": offset, "past_prerolls": past}

    # When NeXroll looks at Plex's sessions again before a write, in seconds
    # after the look that saw nothing. Plex reports nothing for about 2 s
    # between two items of one playback, and a playback that was only just
    # started may take a few seconds to show. Looks 3 and 7 s on can't all land
    # in gaps unless the items between them run about a second; with a single
    # second look 5 s on, a 3-second bumper could line both up.
    _CONFIRM_PROBE_OFFSETS = (3.0, 7.0)

    def _confirm_nothing_playing(self, setting) -> Optional[int]:
        """Look at Plex's sessions again, twice, before writing.

        NeXroll only looks when it has a change to make, and the gap grace only
        covers a playback it has already seen. So a look that landed in the
        ~2 s between the Coming Soon grid and the first trailer of a playback
        NeXroll had never seen found nothing playing, the write went through,
        and Plex failed to play that trailer (user report and log, November 5:
        a blend of two trailer sequences rewrote the list every 3 minutes and
        no write was ever held). A playback a later look sees counts from then
        and holds the write as usual.

        Returns the blocking count from the last look (None if Plex couldn't
        be asked, which the caller treats as nothing playing, as before).
        """
        offsets = self._confirm_probe_offsets
        if not offsets:
            return 0
        first_at = self._session_probe_at
        if first_at is not None and first_at == self._probe_confirmed_at:
            return 0  # this cached look already was the last of the series
        if first_at is None or (datetime.datetime.now() - first_at).total_seconds() > offsets[0]:
            # The look that saw nothing is too old to start from; take a fresh one.
            self._session_probe_at = None
            count = self._plex_blocking_session_count(setting)
            if count != 0:
                return count
            first_at = self._session_probe_at or datetime.datetime.now()
        for offset in offsets:
            wait = offset - (datetime.datetime.now() - first_at).total_seconds()
            if wait > 0:
                self._sleep(wait)
            self._session_probe_at = None
            count = self._plex_blocking_session_count(setting)
            if count != 0:
                if count:
                    _scheduler_verbose(f"Playback guard: a later look found {count} playback(s) starting; "
                                       f"holding the write")
                return count
        self._probe_confirmed_at = self._session_probe_at
        return 0

    def _playback_guard_minutes(self, setting) -> int:
        """The configured guard window in minutes; 0 means the guard is off."""
        return normalize_playback_guard_minutes(getattr(setting, "playback_guard_minutes", None))

    def _plex_blocking_session_count(self, setting) -> Optional[int]:
        """Sessions a preroll-list rewrite could disturb, or None if unknown."""
        self._plex_active_session_count(setting)
        return self._session_probe_blocking

    def _defer_preroll_write(self, setting, context: str) -> bool:
        """True when a preroll-setting write must wait for playback to finish.

        Plex does not snapshot the preroll list when playback begins - it
        resolves the next entry from the CinemaTrailersPrerollID preference as
        it advances. Rewriting that preference mid-playback makes Plex reach for
        an entry that is no longer there, and it hangs instead of playing the
        next trailer or preroll.

        Deferring costs nothing: prerolls only take effect at the *start* of a
        playback, so an apply that lands during the gap before the next one is
        indistinguishable from an immediate one. Callers return False so the
        existing retry path picks the work up on a later tick.

        A probe failure is treated as "nothing playing" - if Plex is unreachable
        the write will fail anyway, and we must never let an unreachable server
        wedge scheduling permanently.
        """
        minutes = self._playback_guard_minutes(setting)
        if os.environ.get("NEXROLL_ALLOW_MIDPLAYBACK_PREROLL_WRITES") == "1" or minutes == 0:
            if self._deferred_write_since is not None:
                _scheduler_log(f"Playback guard is off; applying deferred preroll change ({context})", event=True)
                self._deferred_write_since = None
                self._deferred_write_context = None
            return False
        if self._preroll_window_seconds != minutes * 60.0:
            self._preroll_window_seconds = minutes * 60.0
            self._session_probe_at = None  # the cached count used the old window

        count = self._plex_blocking_session_count(setting)
        if count == 0:
            count = self._confirm_nothing_playing(setting)
        if not count:
            if self._deferred_write_since is not None:
                waited = (datetime.datetime.now() - self._deferred_write_since).total_seconds()
                # Often nothing finished: the movies are still on, past their prerolls.
                what = ("Plex playback is past its prerolls" if self._session_probe_count
                        else "Playback finished")
                _scheduler_log(
                    f"{what}; applying deferred preroll change ({context}) "
                    f"after waiting {int(waited)}s",
                    event=True,
                )
                self._deferred_write_since = None
                self._deferred_write_context = None
            return False

        self._deferred_write_context = context
        if self._deferred_write_since is None:
            self._deferred_write_since = datetime.datetime.now()
            _scheduler_log(
                f"Deferring preroll change ({context}): {count} Plex video session(s) started in the "
                f"last {minutes} minutes may still be in their prerolls. "
                f"Changing prerolls now would make Plex hang on its next preroll. "
                f"It applies once they reach the movie (Settings > General > Playback guard).",
                event=True,
            )
        else:
            _scheduler_verbose(f"Still deferring preroll change ({context}); {count} session(s) playing")
        return True

    def deferred_write_state(self) -> Optional[dict]:
        """What a preroll write is currently waiting on, for the UI to explain.

        The guard is deliberate and correct, but it is entirely invisible: the
        dashboard reads applied state, sees nothing change, and reports whatever
        it last knew. Handing it the reason lets it say so instead.
        """
        since = self._deferred_write_since
        if since is None:
            return None
        return {
            "since": since.isoformat(),
            "seconds": int((datetime.datetime.now() - since).total_seconds()),
            "context": self._deferred_write_context,
            "window_minutes": int(self._preroll_window_seconds // 60),
        }

    def plex_behind(self, setting) -> bool:
        """Whether Plex hasn't taken what the settings say is showing.

        The dashboard reads the recorded state, which is set even when Plex
        refused the change (so Jellyfin/Emby and the user still see the
        schedule that won). This says when Plex is still on an older list.
        False while the playback guard holds a write: the dashboard explains
        that wait separately. Sequence-only schedules aren't tracked here.
        """
        if setting is None or self._deferred_write_since is not None:
            return False
        schedule_id = getattr(setting, "active_schedule_id", None)
        filler = getattr(setting, "filler_active", None)
        if filler:
            return self._filler_key != filler
        if self._plex_pending is not None and self._plex_pending == (
                schedule_id, getattr(setting, "active_category", None)):
            return True
        if self._blend_pending is not None and self._blend_pending[1] == schedule_id:
            return True
        return False

    def _note_plex_write(self, local_paths, what: str) -> None:
        """Record a list Plex took: the files in it (local paths), and what it was.

        Every write that succeeds comes through here, so _applied_local_paths
        is the list Plex has (retention, removed files and the gone-file check
        rely on it) and the Scheduler tile's "Last applied" names a real write.
        It used to read schedules' last_run, which is stamped even when an
        apply fails and on every blend partner each tick.
        """
        self._applied_local_paths = {os.path.abspath(p) for p in (local_paths or []) if p}
        self._plex_list_empty = not self._applied_local_paths
        if self._applied_local_paths:
            self._empty_category_logged = None
        try:
            at = _localized_now()
        except Exception:
            at = datetime.datetime.now()
        self._last_plex_write = {"at": at.isoformat(), "what": what}

    def last_plex_write(self) -> Optional[dict]:
        """When Plex last took a preroll list from the scheduler, and what it was."""
        return dict(self._last_plex_write) if self._last_plex_write else None

    def playback_blocks_manual_write(self, setting) -> int:
        """Plex playbacks a manual apply would disturb right now (0 if none).

        Apply buttons and the external API wrote Plex at once, so applying a
        category while someone sat in their prerolls made Plex skip the next
        one. They write now or not at all (nothing queues them), so this looks
        the way the scheduler does, later looks included, without recording a
        deferral the dashboard would report. 0 when the guard is off or Plex
        can't be asked.
        """
        if os.environ.get("NEXROLL_ALLOW_MIDPLAYBACK_PREROLL_WRITES") == "1":
            return 0
        minutes = self._playback_guard_minutes(setting)
        if minutes == 0 or not getattr(setting, "plex_url", None):
            return 0
        if self._preroll_window_seconds != minutes * 60.0:
            self._preroll_window_seconds = minutes * 60.0
            self._session_probe_at = None
        count = self._plex_blocking_session_count(setting)
        if count == 0:
            count = self._confirm_nothing_playing(setting)
        return count or 0

    def _check_listed_files(self) -> None:
        """Rewrite Plex's list when a file in it has gone.

        Renaming a preroll or moving it to another category's folder, replacing
        or converting its video, the Trash, Remove Missing, a moved NeX-Up
        folder or a file deleted outside NeXroll all leave the old path in the
        list Plex was given, and Plex fails when it reaches that entry. The
        five-minute verification put category schedules right; a fixed
        sequence or a filler was never rewritten. Acts once per set of missing
        files: if the library still lists them, the rewrite can't drop them.
        """
        listed = self._applied_local_paths
        if not listed:
            return
        # One look per folder first. A folder that is gone is most likely
        # storage that is offline (a network share), not a moved file; a
        # rewrite can't help then, and on an offline share every file check
        # can take seconds, which would stall this loop.
        by_folder = {}
        for path in listed:
            by_folder.setdefault(os.path.dirname(path), []).append(path)
        missing = frozenset(
            path
            for folder, paths in by_folder.items() if os.path.isdir(folder)
            for path in paths if not os.path.exists(path)
        )
        if not missing or missing == self._missing_listed:
            if not missing:
                self._missing_listed = frozenset()
            return
        self._missing_listed = missing
        names = ", ".join(sorted(os.path.basename(p) for p in missing)[:3])
        more = f" and {len(missing) - 3} more" if len(missing) > 3 else ""
        _scheduler_log(f"{len(missing)} file(s) in Plex's preroll list are gone ({names}{more}); "
                       f"giving Plex a new list")
        self.request_plex_refresh("a listed preroll was moved or deleted")

    def retire_trailer_files(self, paths, reason: str = "removed", db=None) -> dict:
        """Delete trailer files, keeping any that Plex's list may still hold.

        Call after the trailer's rows are deleted and committed. A kept file
        stays on disk until Plex's list no longer has it: the next tick rewrites
        the list from the database (request_plex_refresh) and the loop deletes
        the file once Plex has the new one (_purge_retired_files). See
        backend/retired_files.py.
        """
        from backend import retired_files
        own = db is None
        db = db or SessionLocal()
        try:
            setting = db.query(models.Setting).first()
            result = retired_files.retire(paths, setting)
            if result["kept"]:
                names = ", ".join(os.path.basename(p) for p in result["kept"][:3])
                more = f" and {len(result['kept']) - 3} more" if len(result["kept"]) > 3 else ""
                _scheduler_log(f"Kept {len(result['kept'])} {reason} trailer file(s) Plex's preroll list still has "
                               f"({names}{more}); they are deleted once Plex has the new list")
                # The caller's session: it may still hold the uncommitted delete.
                self.request_plex_refresh(f"{reason} trailer", db=db)
        finally:
            if own:
                db.close()
        return result

    def request_plex_refresh(self, reason: str, db=None) -> None:
        """Rewrite Plex's preroll list from the database on the next tick.

        Whatever is showing (a category, a sequence, a blend, filler or the
        fallback) is written again, through the playback guard as usual.

        Deliberately lock-free: the Library Trailers sync calls this from the
        event loop, and a tick can hold the lock for seconds. A tick running
        now may clear these marks with a list it built before the rows went;
        _purge_retired_files then sees Plex still has the file and asks again.
        """
        own = db is None
        db = db or SessionLocal()
        try:
            setting = db.query(models.Setting).first()
            schedule_id = getattr(setting, "active_schedule_id", None) if setting else None
            category_id = getattr(setting, "active_category", None) if setting else None
        finally:
            if own:
                db.close()
        self._refresh_reason = reason
        self._refresh_requested_at = datetime.datetime.now()
        if category_id:
            self._plex_pending = (schedule_id, category_id)  # category, fallback
        if schedule_id:
            self._last_rotation_time.pop(schedule_id, None)  # sequences
        if self._blend_key:
            self._blend_pending = (self._blend_key, schedule_id)
            self._blend_rotated_at = None
        self._filler_key = None

    # How often a kept file that Plex's list still holds asks for another
    # rewrite, should the first one not have taken it out.
    _RETIRED_REFRESH_SECONDS = 600

    def _purge_retired_files(self) -> None:
        """Delete kept trailer files once Plex's list no longer has them."""
        from backend import retired_files
        if not retired_files.pending():
            return
        db = SessionLocal()
        try:
            setting = db.query(models.Setting).first()
            result = retired_files.purge(setting, lambda paths: retired_files.referenced_paths(db, paths))
        finally:
            db.close()
        if result["deleted"]:
            _scheduler_log(f"Deleted {len(result['deleted'])} removed trailer file(s) now that Plex has a new list")
        if result["held"] and self._deferred_write_since is None:
            asked = self._refresh_requested_at
            if asked is None or (datetime.datetime.now() - asked).total_seconds() >= self._RETIRED_REFRESH_SECONDS:
                self.request_plex_refresh("removed trailer")

    def _log_apply_outcome(self, failure_message: str, subject: str, level: str = "ERROR") -> None:
        """Report an apply that did not happen, saying which of the two it was.

        The playback guard holds preroll writes back while Plex is playing, and
        the retry lands them in the gap before the next playback, so a deferral
        is not a failure. Logging it as one turned a single evening's viewing
        into 246 warnings about a guard working exactly as designed.
        """
        if self._deferred_write_since is not None:
            _scheduler_verbose(f"Waiting for playback to finish before applying {subject}")
        else:
            _scheduler_log(failure_message, level=level)

    def _refresh_linked_holiday_dates_if_needed(self, db: Session, now: datetime.datetime) -> None:
        """Persist current-year variable holiday dates once per local day."""
        refresh_day = now.date()
        if self._last_holiday_date_refresh_day == refresh_day:
            return

        from backend.schedule_recurrence import refresh_linked_holidays
        result = refresh_linked_holidays(db, now, self)
        if result["updated_count"]:
            _scheduler_log(f"Refreshed {result['updated_count']} linked holiday schedule date(s) for {now.year}")
        self._last_holiday_date_refresh_day = refresh_day

    def _backfill_missing_next_run(self, db: Session) -> None:
        """Give schedules that have never fired a next_run.

        next_run was only ever written when a schedule activated, so one that
        has not run yet carried NULL. Consumers fall back to start_date, and a
        monthly schedule deliberately stores start_date as the sentinel
        2000-01-01 -- so the schedules list showed "Jan 1" for a schedule set to
        October. Nothing had asked for the date that this class could already
        work out.
        """
        try:
            pending = db.query(models.Schedule).filter(models.Schedule.next_run.is_(None)).all()
        except Exception:
            return
        filled = 0
        for schedule in pending:
            try:
                computed = self._calculate_next_run(schedule)
            except Exception:
                continue
            if computed is not None:
                schedule.next_run = computed
                filled += 1
        if filled:
            try:
                db.commit()
                _scheduler_log(f"Filled next_run for {filled} schedule(s) that had never run")
            except Exception:
                db.rollback()

    def _check_and_execute_schedules(self):
        """Serialize every scheduler tick, including request-triggered checks."""
        with self._schedule_check_lock:
            return self._check_and_execute_schedules_locked()

    def _check_and_execute_schedules_locked(self):
        """Evaluate schedules, apply active category to Plex, and handle fallback when idle."""
        db = SessionLocal()
        try:
            # Use local time (per Setting.timezone) for comparisons since schedules are stored as naive local datetimes
            now = _localized_now(db)
            self._refresh_linked_holiday_dates_if_needed(db, now)
            self._backfill_missing_next_run(db)
            schedules = db.query(models.Schedule).filter(models.Schedule.is_active == True).all()

            # Determine active schedules (window-aware)
            active = [s for s in schedules if self._is_schedule_active(s, now)]

            # Ensure a settings row exists to track current active category
            setting = db.query(models.Setting).first()
            if not setting:
                setting = models.Setting(plex_url=None, plex_token=None, active_category=None)
                db.add(setting)
                db.commit()
                db.refresh(setting)

            # Check passive mode (coexistence mode) - if enabled and no active schedules, skip all preroll management
            # This allows other preroll managers (like Preroll Plus) to control prerolls outside scheduled times
            passive_mode = getattr(setting, "passive_mode", False)
            if passive_mode and not active:
                state_key = "passive_mode_idle"
                if self._last_logged_state != state_key:
                    _scheduler_log(f"Passive mode enabled - no active schedules, skipping preroll management (allowing other preroll managers to control)")
                    self._last_logged_state = state_key
                    self._last_logged_time = now
                return  # Exit early - don't apply prerolls or fallback

            # Respect the temporary override window set by a manual apply.
            # BUT: active schedules always take priority over overrides — the override only
            # protects manually applied prerolls when NO schedules are in their active window.
            try:
                ovr = getattr(setting, "override_expires_at", None)
            except Exception:
                ovr = None
            if ovr is not None:
                try:
                    if now < ovr and not active:
                        # Override is active AND no schedules need to run — respect override
                        state_key = f"override:{ovr.isoformat()}"
                        if self._last_logged_state != state_key or (self._last_logged_time and (now - self._last_logged_time).total_seconds() > 60):
                            _scheduler_log(f"override active until {ovr.isoformat()}; no active schedules — skipping schedule apply")
                            self._last_logged_state = state_key
                            self._last_logged_time = now
                        return
                    elif now < ovr and active:
                        # Override is active BUT schedules are active — schedules win
                        active_names = ', '.join(f"'{s.name}'" for s in active[:3])
                        state_key = f"override_overridden:{ovr.isoformat()}:{len(active)}"
                        if self._last_logged_state != state_key:
                            _scheduler_log(f"override active until {ovr.isoformat()} but {len(active)} schedule(s) active ({active_names}) — schedules take priority")
                            self._last_logged_state = state_key
                            self._last_logged_time = now
                        # Clear the override since a schedule is taking over
                        setting.override_expires_at = None
                        db.commit()
                except Exception:
                    # If comparison fails for any reason, ignore override
                    pass

            desired_category_id = None
            chosen_schedule = None
            current_fallback_id = None
            blend_schedules = []  # Schedules to blend together
            fallback_needs_apply = False

            if active:
                # Exclusive wins outright; else two or more blend schedules take
                # turns; else the highest priority wins (select_schedules).
                kind, chosen_schedule, blend_schedules = select_schedules(active)
                if kind != "blend":
                    self._blend_announced = None

                if kind == "exclusive":
                    desired_category_id = chosen_schedule.category_id
                    priority = getattr(chosen_schedule, "priority", 5)

                    state_key = f"exclusive:{chosen_schedule.id}:{desired_category_id}"
                    if self._last_logged_state != state_key:
                        _scheduler_log(f"EXCLUSIVE: '{chosen_schedule.name}' (Priority {priority}) wins exclusively over {len(active)-1} other schedule(s)")
                        self._last_logged_state = state_key
                        self._last_logged_time = now

                    # Store fallback from winning exclusive schedule
                    current_fallback_id = getattr(chosen_schedule, "fallback_category_id", None)
                    stored_fallback = getattr(setting, "last_schedule_fallback", None)
                    if stored_fallback != current_fallback_id:
                        setting.last_schedule_fallback = current_fallback_id
                        db.commit()

                    # Skip to normal apply logic (below the blend section)
                else:
                    # Log blend mode eligibility check
                    blend_candidates = [s for s in active if getattr(s, "blend_enabled", False)]
                    if blend_candidates:
                        blend_names = [f"'{s.name}'" for s in blend_candidates]
                        _scheduler_verbose(f"Blend check: {len(blend_candidates)} schedule(s) with blend enabled: {', '.join(blend_names)}")
                        if len(blend_candidates) == 1:
                            _scheduler_verbose(f"Blend mode requires 2+ overlapping schedules with blend enabled. '{blend_candidates[0].name}' will use normal mode.")

                    if kind == "blend":
                        # Announced when the blend starts or its members change,
                        # not every minute while it runs.
                        announce_key = ",".join(str(s.id) for s in sorted(blend_schedules, key=lambda s: s.id))
                        if self._blend_announced != announce_key:
                            _scheduler_log(f"BLEND MODE ACTIVATED: {len(blend_schedules)} schedules blending together")
                            for bs in blend_schedules:
                                cat_name = bs.category.name if bs.category else f"Category {bs.category_id}"
                                priority = getattr(bs, "priority", 5)
                                _scheduler_log(f"  -> '{bs.name}' (Category: {cat_name}, Priority: {priority})")
                            self._blend_announced = announce_key

                        self._apply_blend(blend_schedules, setting, db, now)
                        return  # Skip normal processing when in blend mode

                    # No exclusive, no blend: the highest priority won.
                    desired_category_id = chosen_schedule.category_id

                # Store the fallback for the WINNING schedule only
                # This ensures that when a schedule wins, its fallback (or lack thereof) takes precedence
                # even if other overlapping schedules have fallbacks defined
                current_fallback_id = getattr(chosen_schedule, "fallback_category_id", None)
                
                # Only update the stored fallback if it's different from what's currently stored
                # This prevents unnecessary database writes and log spam
                stored_fallback = getattr(setting, "last_schedule_fallback", None)
                if stored_fallback != current_fallback_id:
                    setting.last_schedule_fallback = current_fallback_id
                    db.commit()  # Persist the fallback change immediately
                    if current_fallback_id:
                        _scheduler_verbose(f"Schedule '{chosen_schedule.name}' has fallback category {current_fallback_id} (will be used when no schedules are active)")
                    else:
                        _scheduler_verbose(f"Schedule '{chosen_schedule.name}' has no fallback; cleared previous fallback")
                
                # A category is optional for sequence-only schedules. Only flag a
                # missing target when the winner has neither source of prerolls.
                if not desired_category_id and not _has_valid_sequence(chosen_schedule):
                    state_key = f"error:no_category:{chosen_schedule.id}"
                    if self._last_logged_state != state_key:
                        _scheduler_log(f"Schedule '{chosen_schedule.name}' (ID {chosen_schedule.id}) has no category_id set. Cannot apply prerolls.", level="ERROR")
                        self._last_logged_state = state_key
                        self._last_logged_time = now
                    desired_category_id = None
                else:
                    # Use a consistent state key that works with the "already active" check below
                    state_key = f"schedule_active:{chosen_schedule.id}:{desired_category_id}"
                    if self._last_logged_state != state_key:
                        _scheduler_log(f"Active schedule selected: '{chosen_schedule.name}' (ID {chosen_schedule.id}) -> Category {desired_category_id}")
                        self._last_logged_state = state_key
                        self._last_logged_time = now
            else:
                # No active schedules -> check clear_when_inactive setting first
                clear_when_inactive = getattr(setting, "clear_when_inactive", False)
                if clear_when_inactive:
                    # Clear prerolls when no schedule is active
                    state_key = "clearing_inactive"
                    if self._last_logged_state != state_key:
                        _scheduler_log(f"No active schedules; clearing Plex preroll field (clear_when_inactive enabled)")
                        self._last_logged_state = state_key
                        self._last_logged_time = now
                    # Clear prerolls by setting empty string
                    if (self._plex_clear_pending or setting.active_category is not None
                            or getattr(setting, "filler_active", None) is not None
                            or getattr(setting, "active_schedule_id", None) is not None):
                        cleared_ok = self._clear_plex_prerolls(db)
                        # Jellyfin/Emby stop at once; a Plex clear the guard
                        # held is retried here until Plex takes it.
                        self._plex_clear_pending = getattr(cleared_ok, "plex", None) is False
                        if cleared_ok:
                            setting.active_category = None
                            setting.filler_active = None  # Also clear filler state
                            setting.active_schedule_id = None
                            db.commit()
                else:
                    # Use fallback from most recently active schedule
                    stored_fallback = getattr(setting, "last_schedule_fallback", None)
                    if stored_fallback:
                        desired_category_id = stored_fallback
                        state_key = f"fallback:{desired_category_id}"
                        if self._last_logged_state != state_key:
                            fallback_needs_apply = True
                            _scheduler_log(f"No active schedules; using fallback category {desired_category_id} from last active schedule")
                            self._last_logged_state = state_key
                            self._last_logged_time = now
                    else:
                        # Check for Filler Category setting (global gap filler)
                        filler_enabled = getattr(setting, "filler_enabled", False)
                        filler_type = getattr(setting, "filler_type", "category")
                        
                        if filler_enabled:
                            # Apply filler based on type
                            filler_applied = False
                            
                            if filler_type == "category":
                                filler_category_id = getattr(setting, "filler_category_id", None)
                                if filler_category_id:
                                    state_key = f"filler_category:{filler_category_id}"
                                    if self._last_logged_state != state_key:
                                        _scheduler_log(f"No active schedules; using FILLER category {filler_category_id}")
                                        self._last_logged_state = state_key
                                        self._last_logged_time = now
                                    self._apply_filler(f"category:{filler_category_id}", setting, db, now,
                                                       lambda: self._apply_category_to_plex(filler_category_id, db, schedule=None))
                                    filler_applied = True
                                    return  # Filler category applied, exit early
                                    
                            elif filler_type == "sequence":
                                filler_sequence_id = getattr(setting, "filler_sequence_id", None)
                                if filler_sequence_id:
                                    state_key = f"filler_sequence:{filler_sequence_id}"
                                    if self._last_logged_state != state_key:
                                        _scheduler_log(f"No active schedules; using FILLER sequence {filler_sequence_id}")
                                        self._last_logged_state = state_key
                                        self._last_logged_time = now
                                    saved = db.query(models.SavedSequence).filter(
                                        models.SavedSequence.id == filler_sequence_id).first()
                                    self._apply_filler(f"sequence:{filler_sequence_id}", setting, db, now,
                                                       lambda: self._apply_saved_sequence_to_plex(filler_sequence_id, db),
                                                       rotates=bool(saved and sequence_needs_rotation(saved.get_blocks())))
                                    filler_applied = True
                                    return  # Sequence applied, exit early
                                    
                            elif filler_type == "preroll":
                                filler_preroll_id = getattr(setting, "filler_preroll_id", None)
                                if filler_preroll_id:
                                    state_key = f"filler_preroll:{filler_preroll_id}"
                                    if self._last_logged_state != state_key:
                                        _scheduler_log(f"No active schedules; using FILLER preroll {filler_preroll_id}")
                                        self._last_logged_state = state_key
                                        self._last_logged_time = now
                                    self._apply_filler(f"preroll:{filler_preroll_id}", setting, db, now,
                                                       lambda: self._apply_preroll_file_to_plex(filler_preroll_id, db))
                                    filler_applied = True
                                    return  # Fixed preroll applied, exit early

                            elif filler_type == "coming_soon":
                                filler_layout = getattr(setting, "filler_coming_soon_layout", "grid")
                                state_key = f"filler_coming_soon:{filler_layout}"
                                if self._last_logged_state != state_key:
                                    _scheduler_log(f"No active schedules; using FILLER Coming Soon List ({filler_layout})")
                                    self._last_logged_state = state_key
                                    self._last_logged_time = now
                                self._apply_filler(f"coming_soon:{filler_layout}", setting, db, now,
                                                   lambda: self._apply_coming_soon_list_to_plex(filler_layout, db))
                                filler_applied = True
                                return  # Coming soon applied, exit early

                            elif filler_type == "dynamic":
                                filler_filename = getattr(setting, "filler_dynamic_filename", None)
                                if filler_filename:
                                    state_key = f"filler_dynamic:{filler_filename}"
                                    if self._last_logged_state != state_key:
                                        _scheduler_log(f"No active schedules; using FILLER dynamic preroll ({filler_filename})")
                                        self._last_logged_state = state_key
                                        self._last_logged_time = now
                                    self._apply_filler(f"dynamic:{filler_filename}", setting, db, now,
                                                       lambda: self._apply_generated_video_to_plex(
                                                           filler_filename, db, f"dynamic preroll ({filler_filename})"))
                                    filler_applied = True
                                    return  # Dynamic preroll applied, exit early

                            if not filler_applied:
                                state_key = "filler_not_configured"
                                if self._last_logged_state != state_key:
                                    _scheduler_log(f"Filler enabled but not configured properly; Plex preroll will remain unchanged")
                                    self._last_logged_state = state_key
                                    self._last_logged_time = now
                                # Clear stale active_category so dashboard doesn't show an old schedule
                                if setting.active_category is not None or getattr(setting, "active_schedule_id", None) is not None:
                                    setting.active_category = None
                                    setting.active_schedule_id = None
                                    db.commit()
                        else:
                            state_key = "no_schedules"
                            if self._last_logged_state != state_key:
                                _scheduler_log(f"No active schedules and no fallback/filler defined; Plex preroll will remain unchanged")
                                self._last_logged_state = state_key
                                self._last_logged_time = now
                            # Clear stale active_category so dashboard doesn't show an old schedule
                            if setting.active_category is not None or getattr(setting, "active_schedule_id", None) is not None:
                                setting.active_category = None
                                setting.active_schedule_id = None
                                db.commit()

            # Apply category/sequence to Plex
            # First handle sequence-only schedules (no category_id but has sequence)
            if desired_category_id is None and chosen_schedule and _has_valid_sequence(chosen_schedule):
                # Check if this sequence schedule was already applied (avoid re-applying every tick)
                last_rotation = self._last_rotation_time.get(chosen_schedule.id)
                needs_apply = False
                routine = False
                if setting.filler_active is not None:
                    # Filler is currently showing — need to switch to this schedule
                    needs_apply = True
                elif last_rotation is None:
                    # Never applied yet
                    needs_apply = True
                elif getattr(setting, "active_schedule_id", None) != chosen_schedule.id:
                    # Won back from another schedule: Plex has that one's list
                    needs_apply = True
                elif ((now - last_rotation).total_seconds() >= self._rotation_interval_seconds
                      and sequence_needs_rotation(chosen_schedule.sequence)):
                    # Time to rotate random blocks
                    needs_apply = True
                    routine = True

                if needs_apply:
                    applied_ok = self._apply_routinely(
                        routine, lambda: self._apply_schedule_sequence_to_plex(chosen_schedule, db))
                    # State reflects intent (which schedule is the winner), not Plex apply result.
                    # If Plex was unreachable, the sequence had no valid blocks, the category had no
                    # prerolls, etc. — the dashboard should still say "this schedule is active" so
                    # users can see what the scheduler decided. Plex sync is best-effort and will
                    # retry on next tick or via _verify_and_reapply_if_needed.
                    if _plex_took(applied_ok):
                        self._last_rotation_time[chosen_schedule.id] = now
                    setting.active_category = None  # No category to track
                    setting.filler_active = None
                    setting.active_schedule_id = chosen_schedule.id
                    chosen_schedule.last_run = now
                    chosen_schedule.next_run = self._calculate_next_run(chosen_schedule)
                    db.commit()
                    state_key = f"sequence_schedule:{chosen_schedule.id}:{'ok' if applied_ok else 'plex_failed'}"
                    if self._last_logged_state != state_key:
                        msg = f"Applied sequence-only schedule '{chosen_schedule.name}' (ID {chosen_schedule.id})"
                        level = "INFO"
                        if not applied_ok and self._deferred_write_since is not None:
                            msg += " — Plex gets it once current playback reaches the movie"
                        elif not applied_ok:
                            msg += f" — Plex apply failed ({applied_ok.describe() if hasattr(applied_ok, 'describe') else 'no detail'}); dashboard updated anyway"
                            level = "WARNING"
                        _scheduler_log(msg, level=level)
                        self._last_logged_state = state_key
                        self._last_logged_time = now
                else:
                    # Ensure active_schedule_id is set (covers first scheduler tick after upgrade)
                    if getattr(setting, "active_schedule_id", None) != chosen_schedule.id:
                        setting.active_schedule_id = chosen_schedule.id
                        db.commit()
                    state_key = f"sequence_schedule:{chosen_schedule.id}"
                    if self._last_logged_state != state_key:
                        _scheduler_log(f"Sequence schedule '{chosen_schedule.name}' already active")
                        self._last_logged_state = state_key
                        self._last_logged_time = now
            elif desired_category_id and setting.active_category != desired_category_id:
                applied_ok = False
                if chosen_schedule and _has_valid_sequence(chosen_schedule):
                    applied_ok = self._apply_schedule_sequence_to_plex(chosen_schedule, db)
                    if _plex_took(applied_ok) and chosen_schedule.id:
                        self._last_rotation_time[chosen_schedule.id] = now
                else:
                    applied_ok = self._apply_category_to_plex(desired_category_id, db, schedule=chosen_schedule)
                pending_key = (chosen_schedule.id if chosen_schedule else None, desired_category_id)
                self._plex_pending = None if _plex_took(applied_ok) else pending_key
                # State reflects intent (which schedule is the winner), not Plex apply result.
                # Plex apply can fail for reasons that should not hide the active schedule from
                # the dashboard: empty category (no prerolls), Plex unreachable, broken paths.
                # Update state unconditionally; log the failure for diagnostics.
                setting.active_category = desired_category_id
                setting.filler_active = None
                setting.active_schedule_id = chosen_schedule.id if chosen_schedule else None
                if chosen_schedule:
                    chosen_schedule.last_run = now
                    chosen_schedule.next_run = self._calculate_next_run(chosen_schedule)
                db.commit()
                # Name the server. With more than one configured, "apply failed"
                # on its own does not say which one, and a household with a
                # healthy Jellyfin and a dead Plex reads as totally broken.
                sched_name = chosen_schedule.name if chosen_schedule else 'N/A'
                if getattr(applied_ok, "plex", None) is False and self._deferred_write_since is not None:
                    _scheduler_log(
                        f"Category {desired_category_id} (schedule '{sched_name}') is active; Plex gets it "
                        f"once current playback reaches the movie")
                elif not applied_ok:
                    _scheduler_log(
                        f"Apply failed for category {desired_category_id} (schedule '{sched_name}') "
                        f"— {getattr(applied_ok, 'describe', lambda: 'no detail')()} — dashboard updated anyway",
                        level="WARNING")
                elif getattr(applied_ok, "plex", None) is False:
                    _scheduler_log(
                        f"Partial apply for category {desired_category_id} (schedule '{sched_name}') "
                        f"— {applied_ok.describe()}", level="WARNING")
            elif desired_category_id is None and not (chosen_schedule and _has_valid_sequence(chosen_schedule)):
                state_key = "no_category_to_apply"
                if self._last_logged_state != state_key:
                    _scheduler_log(f"No category to apply (desired_category_id is None)")
                    self._last_logged_state = state_key
                    self._last_logged_time = now
            elif desired_category_id and setting.active_category == desired_category_id:
                # Detect when the WINNER changed (different schedule, same category). If
                # active_schedule_id does not match chosen_schedule.id we MUST re-apply,
                # because the new winner may have a different sequence/mode even though
                # the underlying category is the same. Without this, Plex would keep serving
                # the previous schedule's sequence (or category pool) until the category
                # itself changed.
                previous_schedule_id = getattr(setting, "active_schedule_id", None)
                schedule_changed = bool(
                    (chosen_schedule and previous_schedule_id != chosen_schedule.id)
                    or (chosen_schedule is None and previous_schedule_id is not None)
                )
                filler_changed = getattr(setting, "filler_active", None) is not None

                # Random-block rotation: re-apply a sequence with random picks every
                # `_rotation_interval_seconds` so the random picks actually rotate.
                should_rotate = False
                if chosen_schedule and _has_valid_sequence(chosen_schedule):
                    try:
                        # Plex holds a fixed list, so random picks and conditional
                        # blocks only change when the sequence is re-applied.
                        if sequence_needs_rotation(chosen_schedule.sequence):
                            last_rotation = self._last_rotation_time.get(chosen_schedule.id)
                            if last_rotation is None or (now - last_rotation).total_seconds() >= self._rotation_interval_seconds:
                                should_rotate = True
                    except Exception as e:
                        _scheduler_log(f"SCHEDULER: Error checking rotation for schedule {chosen_schedule.id}: {e}", level="ERROR")

                sequence_needs_retry = bool(
                    chosen_schedule
                    and _has_valid_sequence(chosen_schedule)
                    and self._last_rotation_time.get(chosen_schedule.id) is None
                )

                pending_key = (chosen_schedule.id if chosen_schedule else None, desired_category_id)
                plex_retry = self._plex_pending == pending_key

                if schedule_changed or filler_changed or fallback_needs_apply or should_rotate or sequence_needs_retry or plex_retry:
                    routine = should_rotate and not (schedule_changed or filler_changed or fallback_needs_apply or plex_retry)
                    if chosen_schedule and _has_valid_sequence(chosen_schedule):
                        applied_ok = self._apply_routinely(
                            routine, lambda: self._apply_schedule_sequence_to_plex(chosen_schedule, db))
                    else:
                        applied_ok = self._apply_category_to_plex(desired_category_id, db, schedule=chosen_schedule)
                    # State reflects intent. See note in the matching block above for why
                    # we update unconditionally on apply failure.
                    if _plex_took(applied_ok) and chosen_schedule:
                        self._last_rotation_time[chosen_schedule.id] = now
                    self._plex_pending = None if _plex_took(applied_ok) else pending_key
                    setting.active_schedule_id = chosen_schedule.id if chosen_schedule else None
                    setting.filler_active = None
                    if chosen_schedule:
                        chosen_schedule.last_run = now
                        chosen_schedule.next_run = self._calculate_next_run(chosen_schedule)
                    db.commit()
                    if plex_retry and not (schedule_changed or filler_changed or fallback_needs_apply):
                        # Retried because Plex didn't take it: held for
                        # playback, or it failed (an empty category, say).
                        if self._deferred_write_since is not None:
                            reason = "held for playback"
                        elif self._refresh_reason:
                            reason = f"Plex's list rewritten: {self._refresh_reason}"
                        else:
                            reason = "retrying"
                        if _plex_took(applied_ok):
                            self._refresh_reason = None
                    elif schedule_changed:
                        reason = "winner changed"
                    elif filler_changed:
                        reason = "leaving filler"
                    elif fallback_needs_apply:
                        reason = "entering fallback"
                    elif sequence_needs_retry and not should_rotate:
                        reason = "sequence retry"
                    else:
                        reason = "random rotation"
                    # A rotation held back by the playback guard returns False and
                    # retries each tick until playback reaches the movie; that is
                    # the guard working, not a failure, so it is not a warning.
                    detail = f"; {applied_ok.describe()}" if hasattr(applied_ok, "describe") else ""
                    if chosen_schedule:
                        if applied_ok:
                            _scheduler_log(f"Re-applied schedule '{chosen_schedule.name}' (ID {chosen_schedule.id}): {reason}")
                        else:
                            self._log_apply_outcome(
                                f"Re-apply failed for schedule '{chosen_schedule.name}' ({reason}{detail}) "
                                f"— dashboard updated anyway",
                                f"schedule '{chosen_schedule.name}' ({reason})", level="WARNING")
                    elif applied_ok:
                        _scheduler_log(f"Re-applied fallback category {desired_category_id}: {reason}")
                    else:
                        self._log_apply_outcome(
                            f"Re-apply failed for fallback category {desired_category_id} ({reason}{detail})",
                            f"fallback category {desired_category_id} ({reason})", level="WARNING")
                else:
                    # No re-apply needed, but log occasionally and ensure active_schedule_id
                    # is sane (defensive — schedule_changed already handles it above).
                    state_key = f"schedule_active:{chosen_schedule.id if chosen_schedule else 'none'}:{desired_category_id}"
                    if self._last_logged_state != state_key:
                        _scheduler_log(f"Category {desired_category_id} already active; no change needed")
                        self._last_logged_state = state_key
                        self._last_logged_time = now
                    elif self._last_logged_time and (now - self._last_logged_time).total_seconds() > 300:
                        _scheduler_log(f"Category {desired_category_id} still active")
                        self._last_logged_time = now
            # If no desired_category_id, leave Plex as-is to avoid unintended clears

        finally:
            db.close()

    def _apply_routinely(self, routine: bool, apply):
        """Run an apply, keeping its success out of Events when it is a rotation.

        A rotation rewrites Plex every few minutes; recording each one as an
        event would bury the changes people look for on the Logs page.
        """
        self._routine_apply = routine
        try:
            return apply()
        finally:
            self._routine_apply = False

    def _rotation_due(self, key, now) -> bool:
        last = self._last_rotation_time.get(key)
        return last is None or (now - last).total_seconds() >= self._rotation_interval_seconds

    def _apply_filler(self, filler_key: str, setting, db, now, apply, rotates: bool = False) -> None:
        """Write a filler to Plex when it starts, and again only to rotate it.

        This ran every tick, so Plex got the same filler written every minute
        (and a random filler sequence re-picked every minute), with an event
        logged each time. Now it is written when filler starts, after a
        restart, and on the rotation interval for a sequence with random or
        conditional blocks. A write the playback guard held is retried.

        Jellyfin and Emby play whatever ``filler_active`` says when playback
        starts, so it is recorded as soon as any server took the filler. Only
        the Plex write waits for the guard, and is retried until Plex has it.
        """
        starting = setting.filler_active != filler_key or self._filler_key != filler_key
        rotate_key = f"filler:{filler_key}"
        if not starting and not (rotates and self._rotation_due(rotate_key, now)):
            return
        applied_ok = self._apply_routinely(not starting, apply)
        if applied_ok and setting.filler_active != filler_key:
            setting.filler_active = filler_key
            setting.active_category = None  # Clear normal category tracking
            setting.active_schedule_id = None
            db.commit()
        if _plex_took(applied_ok):
            self._filler_key = filler_key
            self._last_rotation_time[rotate_key] = now

    def _apply_blend(self, blend_schedules, setting, db, now) -> None:
        """Blend mode: pick one of the blending schedules per rotation interval.

        The pick used to change on every tick, so Plex was rewritten most
        minutes, while a sequence picked twice running kept its old random
        picks. Now the pick changes once per interval, immediately when the
        set of blending schedules changes, and each rotation re-picks the
        random blocks of a sequence even when the same schedule wins again.

        Jellyfin and Emby play the schedule recorded in the settings when
        playback starts, so the pick is recorded as soon as any server took
        it. A pick Plex hasn't taken yet (held for playback) is kept and
        retried each tick, rather than picked afresh, so the plugin servers
        don't switch schedules every minute while Plex waits.

        A schedule with nothing to play (a category with no enabled prerolls)
        is left out of the pick. It used to be picked, fail, and be kept as
        "held" and retried every tick, so the blend never moved on: on
        production (November 6) an empty Thanksgiving kept Christmas off Plex
        all day, and Plex went on playing the night before's list. A pick no
        server took is now dropped, so the next tick picks again.
        """
        blend_key = ",".join(str(s.id) for s in sorted(blend_schedules, key=lambda s: s.id))
        for sched in blend_schedules:
            sched.last_run = now
        due = (self._blend_key != blend_key or self._blend_rotated_at is None
               or (now - self._blend_rotated_at).total_seconds() >= self._rotation_interval_seconds
               or setting.filler_active is not None)
        if not due:
            db.commit()
            return

        playable = [s for s in blend_schedules if schedule_can_play(db, s)]
        skipped = tuple(s.id for s in blend_schedules if s not in playable)
        if self._blend_skipped_logged != (blend_key, skipped):
            for s in blend_schedules:
                if s.id in skipped:
                    cat_name = s.category.name if s.category else f"category {s.category_id}"
                    _scheduler_log(f"BLEND: '{s.name}' is left out: '{cat_name}' has no enabled prerolls",
                                   level="WARNING")
            self._blend_skipped_logged = (blend_key, skipped)
        if not playable:
            # Nothing to play, so nothing plays: Plex gets an empty list (once:
            # an empty list isn't written again), and Jellyfin/Emby find no
            # category prerolls in the blend either.
            self._blend_pending = None
            result = self._clear_plex_prerolls(db, "none of the blended schedules has prerolls",
                                               what="Nothing to play (blend)")
            if result:
                setting.active_category = None
                setting.active_schedule_id = None
                setting.filler_active = None
            db.commit()
            if _plex_took(result):
                self._blend_key = blend_key
                self._blend_rotated_at = now
            return

        pending = self._blend_pending
        held = [s for s in playable if pending and pending == (blend_key, s.id)]
        chosen = held[0] if held else random.choice(playable)
        has_sequence = _has_valid_sequence(chosen)
        unchanged = (not held
                     and self._blend_key == blend_key
                     and getattr(setting, "active_schedule_id", None) == chosen.id
                     and setting.filler_active is None
                     and not (has_sequence and sequence_needs_rotation(chosen.sequence)))
        if unchanged:
            # Same category won again: Plex already has it and picks itself.
            self._blend_rotated_at = now
            db.commit()
            return

        routine = self._blend_key == blend_key
        if has_sequence:
            applied_ok = self._apply_routinely(routine, lambda: self._apply_schedule_sequence_to_plex(chosen, db))
        else:
            applied_ok = self._apply_routinely(routine, lambda: self._apply_category_to_plex(chosen.category_id, db, chosen))
        kind = "MIX BLEND" if any(_has_valid_sequence(s) for s in blend_schedules) else "CAT BLEND"
        if applied_ok:
            # Some server has it: record it for Jellyfin/Emby straight away.
            setting.active_category = None if has_sequence else chosen.category_id
            setting.active_schedule_id = chosen.id
            setting.filler_active = None
            for sched in blend_schedules:
                sched.next_run = self._calculate_next_run(sched)
        db.commit()
        if _plex_took(applied_ok):
            self._blend_key = blend_key
            self._blend_rotated_at = now
            self._blend_pending = None
            what = "sequence" if has_sequence else "category"
            _scheduler_log(f"{kind}: Applied {what} '{chosen.name}' (randomly chosen from {len(blend_schedules)} schedules)")
        else:
            # Keep a pick Jellyfin/Emby took, or one the playback guard holds,
            # so it lands on Plex instead of being swapped every minute. A pick
            # nothing took is dropped and the next tick picks again.
            held_or_taken = bool(applied_ok) or self._deferred_write_since is not None
            self._blend_pending = (blend_key, chosen.id) if held_or_taken else None
            self._log_apply_outcome(f"{kind}: Failed to apply '{chosen.name}'", f"blended schedule '{chosen.name}'",
                                    level="WARNING")

    def _verify_and_reapply_if_needed(self):
        """
        Periodically verify that Plex has the correct prerolls set.
        If there's a mismatch, reapply the current active category.
        This ensures scheduled prerolls remain active even if manually changed or API calls fail.
        """
        # Use the configured timezone, matching the main scheduler loop. Using
        # the host/container clock here can otherwise clear a correct schedule
        # as "stale" when the two timezones differ.
        now = _localized_now()
        
        # Check if enough time has passed since last verification
        if self._last_verification_time:
            elapsed = (now - self._last_verification_time).total_seconds()
            if elapsed < self._verification_interval_seconds:
                return  # Too soon to check again
        
        # Get database session
        db = SessionLocal()
        try:
            # Get current settings
            setting = db.query(models.Setting).first()
            if not setting:
                return

            # Nothing to compare without Plex. Jellyfin/Emby read prerolls from
            # NeXroll on every playback; this check still asked an unconfigured
            # Plex, found its preroll field empty and logged a failed reapply
            # every five minutes.
            if not str(getattr(setting, "plex_url", None) or "").strip():
                self._last_verification_time = now
                return

            # Skip verification in passive mode when no active schedules
            # (Let other preroll managers control prerolls outside scheduled times)
            passive_mode = getattr(setting, "passive_mode", False)
            if passive_mode:
                schedules = db.query(models.Schedule).filter(models.Schedule.is_active == True).all()
                active_schedules = [s for s in schedules if self._is_schedule_active(s, now)]
                if not active_schedules:
                    self._last_verification_time = now
                    return  # Passive mode, no active schedules - skip verification
            
            # Only verify if we have an active category
            if not setting.active_category:
                return
            
            # Skip verification when blend mode is active - blend has its own validation
            if self._blend_mode_active:
                self._last_verification_time = now
                return
            
            # Check if there's an active schedule with a sequence
            # If so, skip verification as sequences have their own rotation logic
            schedules = db.query(models.Schedule).filter(models.Schedule.is_active == True).all()
            active_schedules = [s for s in schedules if self._is_schedule_active(s, now)]
            if active_schedules:
                # Check if any active schedule has a sequence
                for sched in active_schedules:
                    if sched.category_id == setting.active_category and _has_valid_sequence(sched):
                        # Active schedule with sequence - skip verification
                        self._last_verification_time = now
                        return
            
            # CRITICAL: Check if the stored active_category still corresponds to a
            # currently active schedule.  If it doesn't, the category is stale (e.g.
            # "Friday Night Movies" was applied on Friday but today is Saturday).
            # In that case, do NOT reapply the stale category — let the main scheduler
            # loop (_check_and_execute_schedules) pick the correct schedule on its
            # next tick.
            category_still_scheduled = False
            if active_schedules:
                for sched in active_schedules:
                    if sched.category_id == setting.active_category:
                        category_still_scheduled = True
                        break
            
            # Also check if it's a fallback or filler that's legitimately holding this category
            if not category_still_scheduled:
                stored_fallback = getattr(setting, "last_schedule_fallback", None)
                filler_active = getattr(setting, "filler_active", None)
                if stored_fallback == setting.active_category:
                    category_still_scheduled = True  # Fallback is using this category
                elif filler_active and filler_active == f"category:{setting.active_category}":
                    category_still_scheduled = True  # Filler is using this category
            
            if not category_still_scheduled:
                _scheduler_log(
                    f"VERIFICATION: Category {setting.active_category} is no longer backed by an "
                    f"active schedule — clearing stale category and forcing re-evaluation"
                )
                # Clear the stale category so the main loop can properly transition
                setting.active_category = None
                db.commit()
                self._last_verification_time = now
                # Force immediate re-evaluation to apply the correct schedule
                try:
                    self._check_and_execute_schedules()
                except Exception as e:
                    _scheduler_log(f"VERIFICATION: Re-evaluation after stale clear failed: {e}", level="ERROR")
                return
            
            # Use the same m2m + enabled filter as the apply path. Including a
            # disabled preroll here creates a permanent false mismatch that the
            # reapply can never satisfy.
            prerolls = prerolls_for_category_query(db, setting.active_category).all()
            
            if not prerolls:
                return  # No prerolls to verify
            
            # Build expected preroll paths using the same logic as _apply_category_to_plex
            preroll_paths_local = [os.path.abspath(p.path) for p in prerolls]
            
            # Get path mappings from settings
            mappings = []
            try:
                raw = getattr(setting, "path_mappings", None)
                if raw:
                    data = json.loads(raw)
                    if isinstance(data, list):
                        mappings = [m for m in data if isinstance(m, dict) and m.get("local") and m.get("plex")]
            except Exception:
                mappings = []
            
            # Translate local paths to Plex paths using the same function as scheduler
            def _translate_for_plex(local_path: str) -> str:
                return path_mapping.translate(local_path, mappings)
            
            expected_paths = [_translate_for_plex(p) for p in preroll_paths_local]
            
            tracked_schedule = None
            tracked_schedule_id = getattr(setting, "active_schedule_id", None)
            if tracked_schedule_id:
                tracked_schedule = db.query(models.Schedule).filter(
                    models.Schedule.id == tracked_schedule_id
                ).first()

            # Preserve the winner's playlist/random delimiter. Reapplying a
            # playlist category without its schedule used to silently convert
            # it to random mode every five minutes.
            separator = "," if tracked_schedule and getattr(tracked_schedule, "playlist", False) else ";"
            expected_preroll_string = separator.join(expected_paths)
            
            # Get actual preroll setting from Plex
            plex_connector = PlexConnector(setting.plex_url, setting.plex_token)
            actual_preroll_string = plex_connector.get_preroll()
            
            # Normalize for comparison (strip whitespace, handle empty strings)
            expected_normalized = (expected_preroll_string or "").strip()
            actual_normalized = (actual_preroll_string or "").strip()
            
            # Compare expected vs actual
            if expected_normalized != actual_normalized:
                # While the playback guard holds a change back, Plex still has
                # the old list on purpose; that is not news every five minutes.
                if self._deferred_write_since is not None:
                    _scheduler_verbose("VERIFICATION: Plex preroll mismatch (a change is waiting for playback)")
                else:
                    _scheduler_log(f"VERIFICATION: Plex preroll mismatch detected!")
                _scheduler_verbose(f"  Expected: {expected_normalized}")
                _scheduler_verbose(f"  Actual:   {actual_normalized}")
                _scheduler_verbose(f"  Reapplying category {setting.active_category}...")
                
                # Reapply the current category. This check is about Plex and
                # only Plex - it got here by comparing Plex's own preroll string
                # - so read the Plex channel rather than the result's truthiness,
                # which is true when any server took the work. Otherwise a failed
                # Plex write on a host that also runs Jellyfin reported
                # "Successfully reapplied" and left the mismatch in place.
                result = self._apply_category_to_plex(
                    setting.active_category,
                    db,
                    schedule=tracked_schedule,
                )
                if getattr(result, "plex", None) is True:
                    _scheduler_log("VERIFICATION: Successfully reapplied prerolls to Plex")
                    self._plex_pending = None
                else:
                    if self._deferred_write_since is not None:
                        # Held for playback: let the main loop retry it every
                        # tick instead of waiting for the next verification.
                        self._plex_pending = (tracked_schedule_id, setting.active_category)
                    # A reapply the playback guard held back is not a failure.
                    self._log_apply_outcome(
                        f"VERIFICATION: Failed to reapply prerolls to Plex — "
                        f"{getattr(result, 'describe', lambda: 'no detail')()}",
                        "the verified prerolls", level="WARNING")
            elif not self._applied_local_paths:
                # Plex already has this list; after a restart nothing had
                # recorded it, and the gone-file check needs to know it.
                self._applied_local_paths = {os.path.abspath(p) for p in preroll_paths_local}

            # Update last verification time
            self._last_verification_time = now

        except Exception as e:
            _scheduler_log(f"VERIFICATION: check failed: {e}", level="ERROR")
        finally:
            db.close()

    def _is_schedule_active(self, schedule: models.Schedule, now: datetime.datetime, _holiday_dates=None) -> bool:
        """
        Determine whether a schedule should be considered active at 'now'.
        
        Type-specific behavior:
        - daily/weekly/monthly: Date window + recurrence_pattern (weekDays/nthWeekdays/months/monthDays/timeRange)
        - yearly: Matches month/day from start_date each year (ignores year). Supports dynamic
          holiday lookup via holiday_name/holiday_country fields.
        - holiday: Uses holiday_name/holiday_country for dynamic date lookup via Holiday API,
          falls back to month/day from start_date if no holiday fields are set.
        
        NOTE: Both schedule dates and 'now' are expected to be in local time (naive datetimes).
        """
        if not schedule or not getattr(schedule, "start_date", None):
            return False

        schedule_type = getattr(schedule, "type", "") or ""

        def holiday_for_year(name, country, year):
            if _holiday_dates is None:
                return self._get_holiday_date(name, country, year)
            # A next-run search can examine many dates. Resolve once per year
            # for this search, including outages; a later search retries afresh.
            key = (name, country, year)
            if key not in _holiday_dates:
                _holiday_dates[key] = self._get_holiday_date(name, country, year)
            return _holiday_dates[key]

        if recurrence_error(schedule):
            return False
        pattern = parse_recurrence(schedule.recurrence_pattern)
        time_range = pattern.get("timeRange") or {}
        def minutes(value):
            hour, minute = value.split(":")
            return int(hour) * 60 + int(minute)
        start_minutes = minutes(time_range["start"]) if time_range.get("start") else None
        end_minutes = minutes(time_range.get("end") or "23:59")
        current_minutes = now.hour * 60 + now.minute
        recurrence_now = now
        # Overnight hours belong to the evening that starts the occurrence.
        if start_minutes is not None and start_minutes > end_minutes and current_minutes <= end_minutes:
            recurrence_now = (now - datetime.timedelta(days=1)).replace(
                hour=start_minutes // 60, minute=start_minutes % 60, second=0, microsecond=0)

        # Holiday Browser schedules may be intentionally pinned to a future
        # year. Dynamic lookup must not make one recur before its configured
        # first year (using the overnight occurrence's anchor day).
        if (
            (
                schedule_type == "holiday"
                or (
                    getattr(schedule, "holiday_name", None)
                    and getattr(schedule, "holiday_country", None)
                )
            )
            and schedule.start_date.year > recurrence_now.year
        ):
            return False

        # --- Yearly type: match month/day, ignore year ---
        if schedule_type == "yearly":
            # If holiday_name + holiday_country are set, use dynamic Holiday API lookup
            h_name = getattr(schedule, "holiday_name", None)
            h_country = getattr(schedule, "holiday_country", None)
            if h_name and h_country:
                holiday_date = holiday_for_year(h_name, h_country, recurrence_now.year)
                if holiday_date is None:
                    # Holiday API unavailable this tick — fall back to the schedule's
                    # stored start_date (kept current for the year by the holiday
                    # auto-refresh) so a transient lookup failure can't flip the
                    # schedule inactive and alternate which schedule wins.
                    holiday_date = getattr(schedule, "start_date", None)
                if holiday_date:
                    if not (recurrence_now.month == holiday_date.month and recurrence_now.day == holiday_date.day):
                        _scheduler_verbose(f"Schedule '{schedule.name}' (yearly/holiday-dynamic) not active: "
                                           f"today {recurrence_now.month}/{recurrence_now.day} != holiday {holiday_date.month}/{holiday_date.day}")
                        return False
                    # Month/day match — fall through to time range check below
                else:
                    _scheduler_verbose(f"Schedule '{schedule.name}' (yearly/holiday-dynamic) "
                                       f"could not resolve holiday '{h_name}' for {now.year}")
                    return False
            else:
                # Standard yearly. Behavior depends on whether end_date is set:
                #  * end_date present → schedule is active within that month/day range
                #    each year (e.g. Mother's Day: May 1 - May 16, recurs annually).
                #  * end_date absent  → schedule is active ALL YEAR (year-round).
                #    Prior behavior treated this as a single-day-per-year schedule,
                #    which surprised users who created a "Year Round" yearly schedule
                #    without setting end_date and then watched it never apply.
                #    A true single-day yearly is now expressed by setting end_date
                #    to the same day as start_date.
                end = getattr(schedule, "end_date", None)
                if end and not in_yearly_window(schedule.start_date, end, recurrence_now):
                    return False
                # else: no end_date → active all year, fall through to time range check
            # Yearly passed date check — skip to time range check below

        # --- Holiday type: dynamic date lookup ---
        elif schedule_type == "holiday":
            h_name = getattr(schedule, "holiday_name", None)
            h_country = getattr(schedule, "holiday_country", None)
            if h_name and h_country:
                holiday_date = holiday_for_year(h_name, h_country, recurrence_now.year)
                if holiday_date is None:
                    # Holiday API unavailable this tick — fall back to the schedule's
                    # stored start_date so a transient lookup failure can't flip the
                    # schedule inactive and alternate which schedule wins.
                    holiday_date = getattr(schedule, "start_date", None)
                if holiday_date:
                    if not (recurrence_now.month == holiday_date.month and recurrence_now.day == holiday_date.day):
                        _scheduler_verbose(f"Schedule '{schedule.name}' (holiday) not active: "
                                           f"today {recurrence_now.month}/{recurrence_now.day} != {h_name} {holiday_date.month}/{holiday_date.day}")
                        return False
                else:
                    _scheduler_verbose(f"Schedule '{schedule.name}' (holiday) could not resolve '{h_name}' for {now.year}")
                    return False
            else:
                # No holiday fields — fall back to yearly-style month/day from start_date
                if getattr(schedule, "end_date", None):
                    if not in_yearly_window(schedule.start_date, schedule.end_date, recurrence_now):
                        return False
                else:
                    if not (recurrence_now.month == schedule.start_date.month and recurrence_now.day == schedule.start_date.day):
                        return False

        # --- Daily/Weekly/Monthly and others: standard date window check ---
        else:
            date_active = False
            if getattr(schedule, "end_date", None):
                date_active = schedule.start_date <= recurrence_now <= schedule.end_date
            else:
                date_active = recurrence_now >= schedule.start_date
            
            if not date_active:
                return False
        
        if pattern.get("weekDays") and WEEKDAYS[recurrence_now.weekday()] not in pattern["weekDays"]:
            return False
        # "The 2nd Sunday", "the last Monday": the overnight anchor day counts,
        # so a 22:00-02:00 window on the 2nd Saturday also runs into Sunday.
        if pattern.get("nthWeekdays") and not nth_weekday_matches(recurrence_now, pattern["nthWeekdays"]):
            return False
        if pattern.get("months") and recurrence_now.month not in pattern["months"]:
            return False
        if pattern.get("monthDays") and recurrence_now.day not in pattern["monthDays"]:
            return False
        if start_minutes is not None:
            if start_minutes <= end_minutes:
                return start_minutes <= current_minutes <= end_minutes
            return current_minutes >= start_minutes or current_minutes <= end_minutes
        return True

    def _apply_category_to_plex(self, category_id: int, db: Session, schedule: models.Schedule = None) -> bool:
        """
        Apply all prerolls from a category (including many-to-many) to Plex.
        Uses semicolon (random) or comma (sequential) delimiter based on schedule settings.
        If no schedule provided, defaults to random (semicolon).
        """
        if not category_id:
            return ApplyResult()

        # Collect prerolls via the canonical helper (m2m union + enabled filter).
        prerolls = prerolls_for_category_query(db, category_id).all()

        if not prerolls:
            cat_name = "UNKNOWN"
            try:
                cat = db.query(models.Category).filter(models.Category.id == category_id).first()
                if cat:
                    cat_name = cat.name
            except Exception:
                pass
            # Nothing to play, so nothing plays: Plex gets an empty list, as
            # Jellyfin and Emby already get nothing. This used to fail and
            # leave Plex's list alone, so the previous schedule's prerolls
            # played all day (production, November 6). The 5-minute
            # verification re-applies the category once it has prerolls.
            if self._empty_category_logged != category_id:
                _scheduler_log(f"Category '{cat_name}' has no enabled prerolls; no prerolls play until it has some",
                               level="WARNING")
                self._empty_category_logged = category_id
            return self._clear_plex_prerolls(db, f"category '{cat_name}' has no enabled prerolls",
                                             what=f"Nothing to play ({cat_name})")

        # Build combined path string for Plex multi-preroll format
        # Determine delimiter from schedule settings (not category)
        preroll_paths_local = [os.path.abspath(p.path) for p in prerolls]
        
        # Use schedule's shuffle/playlist settings to determine delimiter
        # playlist=True means sequential (comma), shuffle=True or default means random (semicolon)
        if schedule and getattr(schedule, "playlist", False):
            delimiter = ","  # Sequential playback
        else:
            delimiter = ";"  # Random playback (default)

        setting = db.query(models.Setting).first()
        plugin = _plugin_channel(setting)

        # The plugin channel is served from the database, so mark the category
        # whenever such a server exists - whether or not Plex is also set up.
        # This used to run only when Plex was absent, which is how a household
        # with both ended up with a correct Plex and a stale Jellyfin.
        if plugin:
            try:
                db.query(models.Category).update({"apply_to_plex": False})
                cat = db.query(models.Category).filter(models.Category.id == category_id).first()
                if cat:
                    cat.apply_to_plex = True
                db.commit()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass

        # Allow secure-store token fallback via PlexConnector; only require URL here
        if not setting or not getattr(setting, "plex_url", None):
            if plugin:
                _scheduler_log(f"Plex not configured; active category {category_id} set for plugin-based server(s)")
                return ApplyResult(plugin=True)
            _scheduler_log("No media server configured (missing Plex URL); cannot apply category.", level="WARNING")
            return ApplyResult()

        # Translate local paths to Plex-accessible paths using configured mappings
        mappings = []
        try:
            raw = getattr(setting, "path_mappings", None)
            if raw:
                data = json.loads(raw)
                if isinstance(data, list):
                    mappings = [m for m in data if isinstance(m, dict) and m.get("local") and m.get("plex")]
        except Exception:
            mappings = []

        def _translate_for_plex(local_path: str) -> str:
            return path_mapping.translate(local_path, mappings)

        preroll_paths_plex = [_translate_for_plex(p) for p in preroll_paths_local]

        # Preflight: ensure translated paths match Plex host platform path style
        connector = PlexConnector(setting.plex_url, setting.plex_token)
        try:
            info = connector.get_server_info() or {}
        except Exception:
            info = {}
        platform_str = str(info.get("platform") or info.get("Platform") or "").lower()

        def _looks_windows_path(s: str) -> bool:
            try:
                if not s:
                    return False
                if s.startswith("\\\\"):
                    return True
                if len(s) >= 3 and s[1] == ":" and (s[2] == "\\" or s[2] == "/"):
                    return True
            except Exception:
                pass
            return False

        def _looks_posix_path(s: str) -> bool:
            try:
                if not s:
                    return False
                if _looks_windows_path(s):
                    return False
                return s.startswith("/")
            except Exception:
                return False

        target_windows = ("win" in platform_str) or ("windows" in platform_str)
        mismatches: list[str] = []
        try:
            for out in preroll_paths_plex:
                if target_windows and _looks_posix_path(out):
                    mismatches.append(out)
                elif (not target_windows) and _looks_windows_path(out):
                    mismatches.append(out)
        except Exception:
            mismatches = []

        if mismatches:
            _scheduler_log(
                f"Path style mismatch with Plex platform '{platform_str}'; example: {mismatches[0]}. "
                f"Plex can't play these paths; add a path mapping in Settings > Path Mappings.",
                level="WARNING")
            return ApplyResult(plex=False, plugin=plugin)

        combined = delimiter.join(preroll_paths_plex)

        # Determine mode from delimiter
        mode_str = 'sequential' if delimiter == ',' else 'random'
        if self._defer_preroll_write(setting, f"category {category_id}"):
            return ApplyResult(plex=False, plugin=plugin)

        _scheduler_log(f"Applying category_id={category_id} with {len(prerolls)} prerolls to Plex (mode={mode_str}, delim={'comma' if delimiter==',' else 'semicolon'})…")
        ok = connector.set_preroll(combined)
        if ok:
            self._note_plex_write(preroll_paths_local,
                                  getattr(schedule, "name", None) or _category_label(db, category_id).strip("'"))
        if ok:
            _scheduler_log(f"SUCCESS setting multi-preroll (mode={mode_str}): {_category_label(db, category_id)}, "
                           f"{len(prerolls)} prerolls", event=not self._routine_apply)
        else:
            _scheduler_log(f"FAIL setting multi-preroll (mode={mode_str}): Plex didn't accept the preroll list "
                           f"for {_category_label(db, category_id)}", level="WARNING")
        if ok:
            # Clear blend mode tracking since we're in normal mode now
            self._blend_mode_active = False
            self._blend_expected_preroll = None
            # Mirror manual "Apply to Plex" behavior so UI reflects the active category
            try:
                db.query(models.Category).update({"apply_to_plex": False})
                cat = db.query(models.Category).filter(models.Category.id == category_id).first()
                if cat:
                    cat.apply_to_plex = True
                db.commit()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass
        return ApplyResult(plex=ok, plugin=plugin)

    def _clear_plex_prerolls(self, db: Session, why: str = "no active schedules, clear_when_inactive enabled",
                             what: str = "Prerolls cleared") -> bool:
        """
        Clear the Plex preroll field (set to empty string).

        Used when no schedules are active and clear_when_inactive is enabled,
        and whenever what is showing has nothing to play (``why`` says which):
        then nothing plays. Leaving Plex's list alone kept the previous
        schedule's prerolls playing all day (production, November 6; JB:
        "have it do nothing"). A list Plex already has empty from us is not
        written again.
        """
        setting = db.query(models.Setting).first()
        plugin = _plugin_channel(setting)

        # Clear the plugin channel's marker whenever such a server exists, not
        # only when Plex is absent. Otherwise a household with both would clear
        # Plex and leave Jellyfin still advertising the last category.
        if plugin:
            try:
                db.query(models.Category).update({"apply_to_plex": False})
                db.commit()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass

        if not setting or not getattr(setting, "plex_url", None):
            if plugin:
                _scheduler_log(f"Plex not configured; nothing plays on plugin-based server(s) ({why})")
                return ApplyResult(plugin=True)
            _scheduler_log("No media server configured (missing Plex URL); cannot clear prerolls.", level="WARNING")
            return ApplyResult()

        if self._plex_list_empty:
            # Plex already has the empty list we gave it.
            return ApplyResult(plex=True, plugin=plugin)

        connector = PlexConnector(setting.plex_url, setting.plex_token)
        if self._defer_preroll_write(setting, f"clearing prerolls ({why})"):
            return ApplyResult(plex=False, plugin=plugin)
        _scheduler_log(f"Clearing Plex preroll field ({why})…")
        ok = connector.set_preroll("")  # Empty string clears prerolls
        if ok:
            self._note_plex_write([], what)
            _scheduler_log(f"SUCCESS clearing Plex preroll field ({why}).", event=True)
        else:
            _scheduler_log("FAIL clearing Plex preroll field.", level="WARNING")
        if ok:
            # Clear blend mode tracking
            self._blend_mode_active = False
            self._blend_expected_preroll = None
            # Clear apply_to_plex flag from all categories
            try:
                db.query(models.Category).update({"apply_to_plex": False})
                db.commit()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass
        return ApplyResult(plex=ok, plugin=plugin)

    def _apply_schedule_sequence_to_plex(self, schedule: models.Schedule, db: Session) -> bool:
        """
        Apply an explicit ordered sequence for a schedule to Plex.
        Sequence format (JSON list):
          - {"type":"random", "category_id": <int>, "count": <int>}
          - {"type":"fixed", "preroll_id": <int>}
        """
        if not schedule or not _has_valid_sequence(schedule):
            _scheduler_log(f"Sequence apply skipped: schedule={'missing' if not schedule else schedule.name}, has_sequence={_has_valid_sequence(schedule)}", level="WARNING")
            return ApplyResult()
        try:
            seq = schedule.sequence
            if isinstance(seq, str):
                seq = json.loads(seq)
            if not isinstance(seq, list):
                return ApplyResult()
        except Exception:
            return ApplyResult()

        # Build ordered list of file paths per sequence steps. Plex only runs
        # prerolls before movies, so a media-type condition is answered as one.
        paths = resolve_sequence_paths(
            seq,
            db,
            ("plex", "schedule", schedule.id),
            fallback_category_id=schedule.category_id,
            context=playback_context(db, media_type="movie", server_type="plex"),
        )

        if not paths and not has_trailer_policy(seq):
            # Nothing to play, so nothing plays (Plex gets an empty list); it
            # used to keep the previous list. Jellyfin and Emby resolve the
            # sequence themselves at playback, as before.
            _scheduler_log(f"Sequence for '{schedule.name}' has nothing to play; no prerolls play")
            return self._clear_plex_prerolls(db, f"sequence '{schedule.name}' has nothing to play",
                                             what=f"Nothing to play ({schedule.name})")

        _scheduler_log(f"Sequence built {len(paths)} paths:")
        for i, p in enumerate(paths):
            _scheduler_verbose(f"  {i+1}. {p}")

        # Choose delimiter: sequences must play in order. Always use playlist (comma) for sequences.
        mode = "playlist"
        delimiter = ","

        setting = db.query(models.Setting).first()
        # Allow secure-store token fallback via PlexConnector; only require URL here
        plugin = _plugin_channel(setting)
        if not setting or not getattr(setting, "plex_url", None):
            # The plugin resolves what to play from the database at playback time, so
            # there is nothing to deliver here - the channel is live either way.
            if plugin:
                _scheduler_log(f"Plex not configured; setting sequence for plugin-based server(s) ({len(paths)} paths)")
                return ApplyResult(plugin=True)
            _scheduler_log("Plex not configured (missing URL); cannot apply sequence.", level="WARNING")
            return ApplyResult()

        # Translate each path to Plex-visible paths using configured mappings
        mappings = []
        try:
            raw = getattr(setting, "path_mappings", None)
            if raw:
                data = json.loads(raw)
                if isinstance(data, list):
                    mappings = [m for m in data if isinstance(m, dict) and m.get("local") and m.get("plex")]
        except Exception:
            mappings = []

        def _translate_for_plex(local_path: str) -> str:
            return path_mapping.translate(local_path, mappings)

        paths_plex = [_translate_for_plex(p) for p in paths]
        
        _scheduler_log(f"After translation, {len(paths_plex)} Plex paths:")
        for i, p in enumerate(paths_plex):
            _scheduler_verbose(f"  {i+1}. {p}")

        # Preflight: ensure translated paths match Plex platform path style
        connector = PlexConnector(setting.plex_url, setting.plex_token)
        try:
            info = connector.get_server_info() or {}
        except Exception:
            info = {}
        platform_str = str(info.get("platform") or info.get("Platform") or "").lower()

        def _looks_windows_path(s: str) -> bool:
            try:
                if not s:
                    return False
                if s.startswith("\\\\"):
                    return True
                if len(s) >= 3 and s[1] == ":" and (s[2] == "\\" or s[2] == "/"):
                    return True
            except Exception:
                pass
            return False

        def _looks_posix_path(s: str) -> bool:
            try:
                if not s:
                    return False
                if _looks_windows_path(s):
                    return False
                return s.startswith("/")
            except Exception:
                return False

        target_windows = ("win" in platform_str) or ("windows" in platform_str)
        mismatches: list[str] = []
        try:
            for out in paths_plex:
                if target_windows and _looks_posix_path(out):
                    mismatches.append(out)
                elif (not target_windows) and _looks_windows_path(out):
                    mismatches.append(out)
        except Exception:
            mismatches = []

        if mismatches:
            _scheduler_log(
                f"Path style mismatch with Plex platform '{platform_str}'; example: {mismatches[0]}. "
                f"Plex can't play these paths; add a path mapping in Settings > Path Mappings.",
                level="WARNING")
            return ApplyResult(plex=False, plugin=plugin)

        combined = delimiter.join(paths_plex)

        if self._defer_preroll_write(setting, f"sequence schedule {getattr(schedule, 'id', '?')}"):
            return ApplyResult(plex=False, plugin=plugin)

        _scheduler_log(f"Applying schedule sequence with {len(paths)} items (mode={mode}, delim={'comma' if delimiter==',' else 'semicolon'})…")
        ok = connector.set_preroll(combined)
        if ok:
            self._note_plex_write(paths, getattr(schedule, "name", None) or "Sequence")
        if ok:
            _scheduler_log(f"SUCCESS setting sequence preroll list: schedule '{getattr(schedule, 'name', '?')}', "
                           f"{len(paths)} items ({mode})", event=not self._routine_apply)
        else:
            _scheduler_log(f"FAIL setting sequence preroll list for schedule '{getattr(schedule, 'name', '?')}'",
                           level="WARNING")
        if ok:
            # Mirror manual "Apply to Plex" behavior: mark schedule's category as applied
            try:
                db.query(models.Category).update({"apply_to_plex": False})
                cat = db.query(models.Category).filter(models.Category.id == schedule.category_id).first()
                if cat:
                    cat.apply_to_plex = True
                db.commit()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass
        return ApplyResult(plex=ok, plugin=plugin)

    def _apply_blended_schedules_to_plex(self, schedules: List[models.Schedule], db: Session) -> bool:
        """
        Apply prerolls from multiple blended schedules to Plex.
        Interleaves prerolls from each schedule for a mixed experience.
        """
        if not schedules:
            return ApplyResult()
        
        _scheduler_log(f"BLEND: Building blended playlist from {len(schedules)} schedules...")

        # Delegate to the canonical helper at module scope.
        def _prerolls_for_category(cid: int):
            return prerolls_for_category_query(db, cid).all()

        # Collect preroll paths from each schedule
        all_schedule_paths = []  # List of (schedule_name, paths_list)
        trailer_policy_present = False
        
        for schedule in schedules:
            paths = []
            
            # If schedule has a sequence, use it
            if _has_valid_sequence(schedule):
                try:
                    seq = schedule.sequence
                    if isinstance(seq, str):
                        seq = json.loads(seq)
                    if isinstance(seq, list):
                        trailer_policy_present = trailer_policy_present or has_trailer_policy(seq)
                        paths.extend(resolve_sequence_paths(
                            seq,
                            db,
                            ("plex", "blend", schedule.id),
                            fallback_category_id=schedule.category_id,
                            context=playback_context(db, media_type="movie", server_type="plex"),
                            log_prefix="BLEND",
                        ))
                except Exception as e:
                    _scheduler_log(f"Error parsing sequence for blended schedule '{schedule.name}': {e}", level="WARNING")
            
            # Otherwise, use the category's prerolls
            elif schedule.category_id:
                pool = [
                    preroll for preroll in _prerolls_for_category(schedule.category_id)
                    if preroll.path and os.path.exists(preroll.path)
                ]
                # For blending, take a random sample (up to 3) from each category to keep it manageable
                if pool:
                    k = min(3, len(pool))
                    picks = random.sample(pool, k) if len(pool) > k else pool
                    for p in picks:
                        paths.append(os.path.abspath(p.path))
            
            if paths:
                all_schedule_paths.append((schedule.name, paths))
                _scheduler_log(f"BLEND:   '{schedule.name}': {len(paths)} prerolls collected")
                for i, p in enumerate(paths[:3]):  # Log first 3 paths
                    _scheduler_verbose(f"      {i+1}. {os.path.basename(p)}")
                if len(paths) > 3:
                    _scheduler_verbose(f"      ... and {len(paths) - 3} more")
        
        if not all_schedule_paths:
            if not trailer_policy_present:
                _scheduler_log("BLEND: No preroll paths collected from any schedule", level="WARNING")
                return False
            all_schedule_paths.append(("No matching trailers", []))
        
        # Interleave paths from all schedules (round-robin)
        final_paths = []
        max_len = max(len(paths) for _, paths in all_schedule_paths)
        for i in range(max_len):
            for schedule_name, paths in all_schedule_paths:
                if i < len(paths):
                    final_paths.append(paths[i])
        
        _scheduler_log(f"BLEND: Blend complete: {len(final_paths)} total prerolls interleaved from {len(all_schedule_paths)} schedules")
        
        # Apply path mappings and send to Plex
        setting = db.query(models.Setting).first()
        plugin = _plugin_channel(setting)
        if not setting or not getattr(setting, "plex_url", None):
            # The plugin resolves what to play from the database at playback time, so
            # there is nothing to deliver here - the channel is live either way.
            if plugin:
                _scheduler_log(f"Plex not configured; applying blended schedules for plugin-based server(s)")
                return ApplyResult(plugin=True)
            _scheduler_log("Plex not configured (missing URL); cannot apply blended schedules.", level="WARNING")
            return ApplyResult()
        
        # Get path mappings
        mappings = []
        try:
            raw = getattr(setting, "path_mappings", None)
            if raw:
                data = json.loads(raw)
                if isinstance(data, list):
                    mappings = [m for m in data if isinstance(m, dict) and m.get("local") and m.get("plex")]
        except Exception:
            mappings = []
        
        def _translate_for_plex(local_path: str) -> str:
            return path_mapping.translate(local_path, mappings)
        
        paths_plex = [_translate_for_plex(p) for p in final_paths]
        
        # Use semicolon (random mode) so Plex picks one random preroll from the blended pool
        # The interleaving ensures fair distribution between schedules in the pool
        delimiter = ";"
        combined = delimiter.join(paths_plex)
        
        connector = PlexConnector(setting.plex_url, setting.plex_token)
        if self._defer_preroll_write(setting, "blended schedules"):
            return ApplyResult(plex=False, plugin=plugin)

        _scheduler_log(f"BLEND: Sending blended playlist to Plex ({len(paths_plex)} prerolls, random mode)...")
        ok = connector.set_preroll(combined)
        if ok:
            # final_paths: ``paths`` here is only the last schedule's share.
            self._note_plex_write(final_paths, "Blend")
        if ok:
            _scheduler_log(f"BLEND: Blended preroll list applied successfully to Plex "
                           f"({len(schedules)} schedules, {len(paths_plex)} prerolls)", event=True)
            # Track blend mode for verification
            self._blend_mode_active = True
            self._blend_expected_preroll = combined
        else:
            self._log_apply_outcome(
                "BLEND: Failed to apply blended preroll list to Plex",
                "the blended preroll list")
        
        return ApplyResult(plex=ok, plugin=plugin)

    def _apply_saved_sequence_to_plex(self, sequence_id: int, db: Session) -> bool:
        """
        Apply a saved sequence by ID to Plex (used for filler sequences).
        This is similar to _apply_schedule_sequence_to_plex but uses SavedSequence instead of Schedule.
        """
        try:
            saved_seq = db.query(models.SavedSequence).filter(models.SavedSequence.id == sequence_id).first()
            if not saved_seq:
                _scheduler_log(f"Filler sequence ID {sequence_id} not found", level="ERROR")
                return False
            
            blocks = saved_seq.get_blocks()
            if not blocks:
                _scheduler_log(f"Filler sequence '{saved_seq.name}' has no blocks", level="WARNING")
                return False
            
            _scheduler_log(f"FILLER: Applying saved sequence '{saved_seq.name}' with {len(blocks)} blocks")
            
            # Build ordered list of file paths per sequence steps
            paths = resolve_sequence_paths(
                blocks,
                db,
                ("plex", "filler-sequence", sequence_id),
                context=playback_context(db, media_type="movie", server_type="plex"),
                log_prefix="FILLER",
            )

            if not paths and not has_trailer_policy(blocks):
                _scheduler_log(f"Filler sequence '{saved_seq.name}' has nothing to play; no prerolls play",
                               level="WARNING")
                return self._clear_plex_prerolls(db, f"filler sequence '{saved_seq.name}' has nothing to play",
                                                 what=f"Nothing to play (filler {saved_seq.name})")
            
            _scheduler_log(f"FILLER: Sequence built {len(paths)} paths")
            
            # Apply path mappings and send to Plex
            setting = db.query(models.Setting).first()
            plugin = _plugin_channel(setting)
            if not setting or not getattr(setting, "plex_url", None):
                # The plugin resolves what to play from the database at playback time, so
                # there is nothing to deliver here - the channel is live either way.
                if plugin:
                    _scheduler_log(f"Plex not configured; applying filler sequence for plugin-based server(s)")
                    return ApplyResult(plugin=True)
                _scheduler_log("Plex not configured (missing URL); cannot apply filler sequence.", level="WARNING")
                return ApplyResult()
            
            # Get path mappings
            mappings = []
            try:
                raw = getattr(setting, "path_mappings", None)
                if raw:
                    data = json.loads(raw)
                    if isinstance(data, list):
                        mappings = [m for m in data if isinstance(m, dict) and m.get("local") and m.get("plex")]
            except Exception:
                mappings = []
            
            def _translate_for_plex(local_path: str) -> str:
                return path_mapping.translate(local_path, mappings)
            
            paths_plex = [_translate_for_plex(p) for p in paths]
            
            # Use comma (playlist mode) for sequences to preserve order
            delimiter = ","
            combined = delimiter.join(paths_plex)
            
            connector = PlexConnector(setting.plex_url, setting.plex_token)
            if self._defer_preroll_write(setting, f"saved sequence {sequence_id}"):
                return ApplyResult(plex=False, plugin=plugin)

            _scheduler_log(f"FILLER: Sending sequence to Plex ({len(paths_plex)} prerolls)...")
            ok = connector.set_preroll(combined)
            if ok:
                self._note_plex_write(paths, f"Filler: {saved_seq.name}")
            if ok:
                _scheduler_log(f"FILLER: Sequence '{saved_seq.name}' applied successfully")
            else:
                self._log_apply_outcome(
                    "FILLER: Failed to apply sequence to Plex",
                    "the filler sequence")
            
            return ApplyResult(plex=ok, plugin=plugin)
        except Exception as e:
            _scheduler_log(f"Error applying filler sequence: {e}", level="ERROR")
            return ApplyResult()

    def _apply_coming_soon_list_to_plex(self, layout: str, db: Session) -> bool:
        """Apply a Coming Soon List video to Plex (used for filler mode)."""
        return self._apply_generated_video_to_plex(
            f"coming_soon_{layout}.mp4", db, f"Coming Soon List ({layout})")

    def _apply_generated_video_to_plex(self, filename: str, db: Session, label: str) -> bool:
        """Apply one video from the NeX-Up generated folder as the Plex preroll.

        Coming Soon lists and dynamic prerolls both live in dynamic_prerolls/ and
        differ only by filename, so filler can point at either through here.
        """
        setting = db.query(models.Setting).first()
        if not setting:
            _scheduler_log(f"Settings not found; cannot apply {label}", level="ERROR")
            return ApplyResult()
        storage_path = getattr(setting, "nexup_storage_path", None)
        if not storage_path:
            _scheduler_log(f"NeX-Up storage path not configured; cannot find {label}", level="WARNING")
            return ApplyResult()
        return self._apply_single_file_to_plex(os.path.join(storage_path, "dynamic_prerolls", filename), db, label)

    def _apply_preroll_file_to_plex(self, preroll_id: int, db: Session) -> bool:
        """Apply one preroll from the library as the Plex preroll (filler)."""
        preroll = db.query(models.Preroll).filter(models.Preroll.id == preroll_id).first()
        if not preroll or not preroll.path:
            _scheduler_log(f"Filler preroll {preroll_id} is no longer in the library", level="WARNING")
            return ApplyResult()
        name = preroll.display_name or preroll.filename or f"preroll {preroll_id}"
        return self._apply_single_file_to_plex(preroll.path, db, f"preroll '{name}'")

    def _apply_single_file_to_plex(self, video_path: str, db: Session, label: str) -> bool:
        """Apply one video file as the whole Plex preroll list (filler)."""
        try:
            setting = db.query(models.Setting).first()
            if not setting:
                _scheduler_log(f"Settings not found; cannot apply {label}", level="ERROR")
                return ApplyResult()

            if not os.path.exists(video_path):
                _scheduler_log(f"{label} video not found: {video_path}", level="WARNING")
                return ApplyResult()
            
            video_path = os.path.abspath(video_path)
            _scheduler_log(f"FILLER: Applying {label} from {video_path}")
            
            # Get path mappings
            mappings = []
            try:
                raw = getattr(setting, "path_mappings", None)
                if raw:
                    data = json.loads(raw)
                    if isinstance(data, list):
                        mappings = [m for m in data if isinstance(m, dict) and m.get("local") and m.get("plex")]
            except Exception:
                mappings = []
            
            def _translate_for_plex(local_path: str) -> str:
                return path_mapping.translate(local_path, mappings)
            
            plex_path = _translate_for_plex(video_path)
            
            plugin = _plugin_channel(setting)
            if not setting.plex_url:
                if plugin:
                    _scheduler_log(f"Plex not configured; applying {label} for plugin-based server(s)")
                    return ApplyResult(plugin=True)
                _scheduler_log(f"Plex not configured; cannot apply {label}", level="WARNING")
                return ApplyResult()
            
            connector = PlexConnector(setting.plex_url, setting.plex_token)
            # Like every other write: one made while prerolls play can stop
            # Plex on the next item. _apply_filler retries it each tick.
            if self._defer_preroll_write(setting, label):
                return ApplyResult(plex=False, plugin=plugin)
            _scheduler_log(f"FILLER: Sending {label} to Plex...")
            ok = connector.set_preroll(plex_path)
            if ok:
                self._note_plex_write([video_path], f"Filler: {label}")
                _scheduler_log(f"FILLER: {label} applied successfully")
            else:
                self._log_apply_outcome(
                    f"FILLER: Failed to apply {label} to Plex", label)
            
            return ApplyResult(plex=ok, plugin=plugin)
        except Exception as e:
            _scheduler_log(f"Error applying {label}: {e}", level="ERROR")
            return ApplyResult()

    def _get_active_schedules(self) -> List[models.Schedule]:
        """Return a list of schedules currently active (for diagnostics/status)."""
        db = SessionLocal()
        try:
            # Use local time (per Setting.timezone) for comparisons since schedules are stored as naive local datetimes
            now = _localized_now(db)
            schedules = db.query(models.Schedule).filter(models.Schedule.is_active == True).all()
            return [s for s in schedules if self._is_schedule_active(s, now)]
        finally:
            db.close()

    def _get_next_holiday_date(self, holiday_name: str, country_code: str) -> Optional[datetime.date]:
        """The next upcoming date for a holiday, rolling into next year once
        this year's has passed."""
        try:
            from backend.holiday_api import HolidayAPI
            found = HolidayAPI.get_next_occurrence(str(holiday_name), str(country_code or "").upper())
            return found[0] if found else None
        except Exception as e:
            _scheduler_verbose(f"Next-occurrence lookup failed for {holiday_name}: {e}")
            return None

    def _get_holiday_date(self, holiday_name: str, country_code: str, year: int) -> Optional[datetime.date]:
        """
        Look up the date for a holiday in a specific year using the Holiday API.
        This handles variable-date holidays like Thanksgiving, Easter, etc.

        Args:
            holiday_name: Name of the holiday (e.g., "Thanksgiving")
            country_code: ISO country code (e.g., "US")
            year: Year to look up

        Returns:
            datetime.date object if found, None otherwise

        No caching here beyond HolidayAPI.get_holidays()'s own TTL cache - an
        earlier per-(name,country,year) cache stored a "not found" result
        forever, so a transient API failure early in the year permanently
        blinded the scheduler to that holiday until process restart. A fresh
        lookup here is cheap (get_holidays() is itself cached), so it's safe
        to just re-derive on every call.
        """
        try:
            from backend.holiday_api import HolidayAPI

            # search_holiday_by_name does an exact (case-insensitive) match
            # before falling back to substring matching, so a schedule named
            # "Christmas" can't silently resolve to "Christmas Eve" or similar.
            holiday = HolidayAPI.search_holiday_by_name(holiday_name, (country_code or "").upper(), year)
            if holiday and holiday.get("date"):
                holiday_date = datetime.datetime.strptime(holiday["date"], "%Y-%m-%d").date()
                _scheduler_verbose(f"Found {holiday_name} in {country_code} {year}: {holiday_date}")
                return holiday_date

            _scheduler_verbose(f"Holiday '{holiday_name}' not found in {country_code} {year}")
            return None

        except Exception as e:
            _scheduler_log(f"SCHEDULER: Error looking up holiday date: {e}", level="ERROR")
            return None

    def _calculate_next_run(self, schedule: models.Schedule) -> Optional[datetime.datetime]:
        """Next eligible instant according to the playback evaluator.

        Metadata describes availability, not priority. Empty legacy recurrence
        means every day within the stored window, for every schedule type.
        """
        if not schedule or not getattr(schedule, "start_date", None) or recurrence_error(schedule):
            return None
        now = _localized_now()
        pattern = parse_recurrence(schedule.recurrence_pattern)
        time_range = pattern.get("timeRange") or {}
        holiday_dates = {}
        if self._is_schedule_active(schedule, now, holiday_dates):
            return now
        annual = schedule.type in ("yearly", "holiday")
        linked = bool(getattr(schedule, "holiday_name", None) and getattr(schedule, "holiday_country", None))
        if annual:
            first_year = max(now.year, schedule.start_date.year) if linked or schedule.type == "holiday" else now.year
            first_day = max(now.date(), datetime.date(first_year, 1, 1))
        else:
            first_day = max(now.date(), schedule.start_date.date())
        times = {datetime.time(), schedule.start_date.time()}
        if time_range.get("start"):
            hour, minute = map(int, time_range["start"].split(":"))
            times.add(datetime.time(hour, minute))
        times = sorted(times)
        # Eight years covers the leap-day gap across non-leap centuries.
        for offset in range(366 * 8 + 1):
            day = first_day + datetime.timedelta(days=offset)
            if not annual and schedule.end_date and day > schedule.end_date.date() + datetime.timedelta(days=1):
                break
            for at in times:
                candidate = datetime.datetime.combine(day, at)
                if candidate > now and self._is_schedule_active(schedule, candidate, holiday_dates):
                    return candidate
        return None

# Global scheduler instance.
#
# In PyInstaller frozen builds main.py runs as __main__, but it can also be
# loaded a SECOND time under the name `backend.main` (e.g. via a stray
# `from backend.main import ...`), which re-executes this module too and would
# otherwise construct a SECOND Scheduler(). When that happens the HTTP route
# handlers and the FastAPI startup_event end up holding different Scheduler
# objects, so /scheduler/status reads an instance that was never started and
# reports "stopped" even while a scheduler loop is actively running.
#
# Anchor the singleton on the `sys` module, which is guaranteed to exist exactly
# once per process regardless of how many times this module is imported or under
# what name. Every copy of this module then shares the identical instance.
import sys as _sys_singleton
_SCHEDULER_SINGLETON_KEY = "_nexroll_scheduler_singleton"
scheduler = getattr(_sys_singleton, _SCHEDULER_SINGLETON_KEY, None)
if scheduler is None:
    scheduler = Scheduler()
    setattr(_sys_singleton, _SCHEDULER_SINGLETON_KEY, scheduler)
