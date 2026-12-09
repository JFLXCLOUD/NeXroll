"""Library > Sound Correction: measure prerolls and level them to one loudness (issue #55).

Prerolls come from everywhere, and their loudness differs by up to 20 dB (a
real library measured -14 to -33 LUFS), so one blasts before the movie and the
next is hard to hear. Plex, Jellyfin and Emby don't level video loudness, so
NeXroll rewrites the file.

How, decided after trial runs on real prerolls (December 2026):

* Measuring is ffmpeg's loudnorm analysis of the first audio track: EBU R128
  integrated loudness, true peak and loudness range.
* Leveling is a plain volume change, capped so the true peak stays at or under
  PEAK_CEILING. Never loudnorm's own pass: with its default loudness range it
  compressed wide-range prerolls (LRA 20 -> 14) and missed the target, and a
  boost into the ceiling made it overshoot. A capped boost lands a little under
  the target instead, with the sound otherwise untouched.
* Video and subtitles are copied; audio is re-encoded (AAC; AC-3 and E-AC-3
  stay themselves). Data streams are left out: a QuickTime timecode track can't
  be written to MP4 and failed the whole file.
* The file is replaced in place, so its path (Plex's list, sequences,
  schedules) stays the same, and Jellyfin/Emby plugins fetch it again because
  its size and date changed. The original is kept in ``.nexroll-originals``,
  a dot folder the scanner skips, and can be put back; leveling again always
  starts from it.
* The swap waits while Plex is in a movie's prerolls (the playback guard) and
  retries while Windows reports the file in use.

Only prerolls in NeXroll's own folder are changed (``managed``); others are
measured. NeX-Up trailers and videos NeXroll makes are left out entirely.
Measuring starts when someone opens the page (or the edit dialog asks), so an
install that never uses this never spends CPU on it.
"""

from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from backend.timeutil import utcnow

DEFAULT_TARGET = -24.0
TARGET_MIN = -31.0
TARGET_MAX = -14.0
# True peak the volume change may raise a file to, in dBTP. Below 0 for the
# overshoot a lossy encoder adds.
PEAK_CEILING = -2.0
# A file within this many LU of the target counts as on target.
ON_TARGET_LU = 1.0
# Smaller changes are not worth rewriting a file for.
MIN_CHANGE_DB = 0.5
# The leveled file must measure within this of what the volume change predicts.
RESULT_TOLERANCE_LU = 2.0
SILENT_BELOW_LUFS = -70.0

LEVELABLE_SUFFIXES = (".mp4", ".m4v", ".mov", ".mkv", ".ts")
_MUXERS = {".mp4": "mp4", ".m4v": "mp4", ".mov": "mov", ".mkv": "matroska", ".ts": "mpegts"}
ORIGINALS_DIR_NAME = ".nexroll-originals"
TEMP_MARK = ".nexroll-leveling"

REPLACE_TRIES = 6
REPLACE_RETRY_SECONDS = 5.0
PLAYBACK_POLL_SECONDS = 15.0
PLAYBACK_MAX_WAIT_SECONDS = 30 * 60
# Network shares can report a file's time with less precision after a remount.
MTIME_SLACK_SECONDS = 2.0
WORKER_START_DELAY_SECONDS = 60.0
WORKER_IDLE_SECONDS = 3600.0
RESULTS_KEPT = 200


class LoudnessError(Exception):
    """A step failed; the message is shown to the user as is."""


def normalize_target(value) -> float:
    """A target in LUFS, clamped to TARGET_MIN..TARGET_MAX, else the default."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return DEFAULT_TARGET
    if math.isnan(number) or math.isinf(number):
        return DEFAULT_TARGET
    return round(min(TARGET_MAX, max(TARGET_MIN, number)), 1)


@dataclass
class Measurement:
    lufs: Optional[float] = None
    peak: Optional[float] = None
    lra: Optional[float] = None
    silent: bool = False
    error: Optional[str] = None


def _number(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def parse_loudnorm(stderr: str) -> Measurement:
    """The input figures from loudnorm's print_format=json block."""
    text = stderr or ""
    end = text.rfind("}")
    start = text.rfind("{", 0, end + 1) if end >= 0 else -1
    if start < 0:
        return Measurement(error="ffmpeg reported no loudness")
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return Measurement(error="ffmpeg reported no loudness")
    lufs = _number(data.get("input_i"))
    if lufs is None:
        return Measurement(error="ffmpeg reported no loudness")
    if math.isinf(lufs) or lufs < SILENT_BELOW_LUFS:
        return Measurement(silent=True)
    peak = _number(data.get("input_tp"))
    lra = _number(data.get("input_lra"))
    return Measurement(
        lufs=round(lufs, 2),
        peak=None if peak is None or math.isinf(peak) else round(peak, 2),
        lra=None if lra is None or math.isinf(lra) else round(lra, 2),
    )


def plan_gain(lufs: float, peak: Optional[float], target: float,
              ceiling: float = PEAK_CEILING) -> tuple:
    """(gain in dB, limited): the volume change that brings ``lufs`` to
    ``target``, cut back so a boost keeps the true peak at ``ceiling``.
    ``limited`` says the peaks allowed less than the target asked."""
    gain = target - lufs
    limited = False
    if gain > 0 and peak is not None and peak + gain > ceiling:
        gain = max(0.0, ceiling - peak)
        limited = True
    return round(gain, 1), limited


def classify(lufs: Optional[float], silent: bool, target: float) -> Optional[str]:
    """'loud', 'quiet', 'ok' or 'silent'; None when not measured."""
    if silent:
        return "silent"
    if lufs is None:
        return None
    difference = lufs - target
    if difference > ON_TARGET_LU:
        return "loud"
    if difference < -ON_TARGET_LU:
        return "quiet"
    return "ok"


def measure_command(ffmpeg: str, path: str) -> list:
    return [ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-i", path,
            "-map", "0:a:0", "-vn", "-sn", "-dn",
            "-af", "loudnorm=print_format=json", "-f", "null", "-"]


def probe_command(ffprobe: str, path: str) -> list:
    return [ffprobe, "-v", "error",
            "-show_entries", "stream=index,codec_type,codec_name,channels,bit_rate:format=duration",
            "-of", "json", path]


def parse_probe(stdout: str) -> dict:
    """{"audio": [stream, ...], "video": count, "duration": seconds or None}."""
    try:
        data = json.loads(stdout or "{}")
    except ValueError:
        data = {}
    streams = data.get("streams") or []
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    video = sum(1 for s in streams if s.get("codec_type") == "video")
    duration = _number((data.get("format") or {}).get("duration"))
    return {"audio": audio, "video": video, "duration": duration if duration and duration > 0 else None}


def _int(value) -> Optional[int]:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def audio_codec_args(streams: list) -> list:
    """Encoder and bitrate for each audio track. AAC unless the source was
    AC-3 or E-AC-3, which players may pass through to a receiver as is; the
    bitrate is never lower than the source's."""
    args = []
    for index, stream in enumerate(streams):
        codec = str(stream.get("codec_name") or "").lower()
        channels = _int(stream.get("channels")) or 2
        source_rate = _int(stream.get("bit_rate"))
        if codec == "ac3":
            encoder = "ac3"
            rate = min(source_rate or (448000 if channels > 2 else 192000), 640000)
        elif codec == "eac3":
            encoder = "eac3"
            rate = min(source_rate or (640000 if channels > 2 else 224000), 1536000)
        else:
            encoder = "aac"
            rate = max(source_rate or 96000 * channels, 64000 * channels, 128000)
            rate = min(rate, 640000)
        args += [f"-c:a:{index}", encoder, f"-b:a:{index}", str(rate)]
    return args


def level_command(ffmpeg: str, source: str, destination: str, gain_db: float,
                  audio_streams: list) -> list:
    """Copy video and subtitles, change every audio track's volume by ``gain_db``."""
    suffix = os.path.splitext(destination)[1].lower()
    command = [ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-v", "error", "-y",
               "-i", source,
               "-map", "0:v?", "-map", "0:a", "-map", "0:s?",
               "-c:v", "copy", "-c:s", "copy",
               "-af", f"volume={gain_db:.2f}dB"]
    command += audio_codec_args(audio_streams)
    command += ["-max_muxing_queue_size", "4096"]
    if suffix in (".mp4", ".m4v", ".mov"):
        command += ["-movflags", "+faststart"]
    command += ["-f", _MUXERS.get(suffix, "mp4"), destination]
    return command


def verify_output(source: dict, output: dict) -> Optional[str]:
    """Why the new file can't replace the old one, or None."""
    if len(output.get("audio") or []) != len(source.get("audio") or []):
        return "the new file is missing an audio track"
    if (output.get("video") or 0) < (source.get("video") or 0):
        return "the new file is missing its video"
    before, after = source.get("duration"), output.get("duration")
    if before and after and abs(before - after) > max(0.5, before * 0.02):
        return f"the new file runs {after:.1f} s instead of {before:.1f} s"
    return None


def file_signature(path: str) -> tuple:
    stat = os.stat(path)
    return stat.st_size, stat.st_mtime


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _norm(path: Optional[str]) -> str:
    if not path:
        return ""
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def _is_within(path: str, directory: Optional[str]) -> bool:
    if not path or not directory:
        return False
    p, d = _norm(path), _norm(directory)
    return p == d or p.startswith(d.rstrip(os.sep) + os.sep)


def originals_folder(path: str, prerolls_dir: Optional[str]) -> str:
    """Where a leveled file's original is kept: one dot folder at the top of
    the preroll folder (so moving or renaming category folders never strands
    it), or beside a file that lives elsewhere. Same volume either way."""
    base = prerolls_dir if _is_within(path, prerolls_dir) else os.path.dirname(path)
    return os.path.join(base, ORIGINALS_DIR_NAME)


def free_original_path(folder: str, key, filename: str) -> str:
    """A name in the originals folder that nothing has. A file already there is
    never reused or removed: it can be the only copy of another file's original
    sound (a second NeXroll on the same folder, or a database restored from
    before a level, numbers its rows from 1 again)."""
    candidate = os.path.join(folder, f"{key}-{filename}")
    number = 2
    while os.path.lexists(candidate):
        candidate = os.path.join(folder, f"{key}-{number}-{filename}")
        number += 1
    return candidate


def keep_original(path: str, destination: str) -> None:
    """A second name for the file (instant, no extra space until the file is
    replaced), or a copy where links aren't possible. Raises FileExistsError
    rather than write over a file already at ``destination``."""
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    try:
        os.link(path, destination)
    except FileExistsError:
        raise
    except (OSError, AttributeError, NotImplementedError):
        if os.path.lexists(destination):
            raise FileExistsError(errno.EEXIST, "already exists", destination)
        shutil.copy2(path, destination)


def replace_with_retry(source: str, destination: str, tries: int = REPLACE_TRIES,
                       delay: float = REPLACE_RETRY_SECONDS, sleep: Callable = time.sleep) -> None:
    """os.replace, tried again while Windows says the file is in use."""
    for attempt in range(tries):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            sleep(delay)


def temp_path_for(path: str) -> str:
    """The file a leveled copy is written to: beside the original (same
    volume, so the swap is a rename) and starting with a dot, so a library
    scan in the meantime never imports it."""
    folder, name = os.path.split(path)
    stem, suffix = os.path.splitext(name)
    return os.path.join(folder, f".{stem}{TEMP_MARK}{suffix}")


def restore_name_for(path: str) -> str:
    """Where a trashed original comes back to: beside the preroll, under a
    name that says what it is."""
    folder, name = os.path.split(path)
    stem, suffix = os.path.splitext(name)
    return os.path.join(folder, f"{stem} (original sound){suffix}")


def _remove_quietly(path: Optional[str]) -> None:
    if not path:
        return
    try:
        os.remove(path)
    except OSError:
        pass


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


@dataclass
class _Job:
    running: bool = False
    action: Optional[str] = None
    target: Optional[float] = None
    total: int = 0
    done: int = 0
    current: str = ""
    waiting: Optional[str] = None
    results: list = field(default_factory=list)
    cancel: bool = False
    started_at: Optional[float] = None
    finished_at: Optional[float] = None

    def public(self) -> dict:
        counts = {}
        for result in self.results:
            counts[result["status"]] = counts.get(result["status"], 0) + 1
        return {
            "running": self.running, "action": self.action, "target": self.target,
            "total": self.total, "done": self.done, "current": self.current,
            "waiting": self.waiting, "cancelling": self.cancel and self.running,
            "results": list(self.results[-RESULTS_KEPT:]), "counts": counts,
            "started_at": self.started_at, "finished_at": self.finished_at,
        }


class LoudnessService:
    """Measuring (a background pass) and leveling/restoring (one job at a time).

    Everything NeXroll-specific comes in through the constructor, so tests can
    run it on a scratch database and folder.
    """

    def __init__(self, *, session_factory, models, ffmpeg: Callable[[], Optional[str]],
                 ffprobe: Callable[[], Optional[str]], resolve_path: Callable[[str], Optional[str]],
                 prerolls_dir: Callable[[], Optional[str]], run: Callable = subprocess.run,
                 blocked_by_playback: Callable[[], int] = lambda: 0,
                 excluded_reason: Callable[[object], Optional[str]] = lambda preroll: None,
                 trash: Optional[Callable[[str, dict], Optional[dict]]] = None,
                 log: Callable[[str], None] = lambda message: None,
                 event: Callable[[str, str], None] = lambda level, message: None,
                 sleep: Callable[[float], None] = time.sleep):
        self._sessions = session_factory
        self._models = models
        self._ffmpeg = ffmpeg
        self._ffprobe = ffprobe
        self._resolve = resolve_path
        self._prerolls_dir = prerolls_dir
        self._run = run
        self._blocked_by_playback = blocked_by_playback
        self._excluded_reason = excluded_reason
        self._trash = trash
        self._log = log
        self._event = event
        self._sleep = sleep
        self._gate = threading.Lock()
        # Held while one file is measured, leveled or restored and while the
        # upkeep runs, so none of them reads a row another is halfway through
        # (the upkeep would take a just-swapped file for a changed one).
        self._files = threading.RLock()
        self._job = _Job()
        self._measuring = {"running": False, "total": 0, "done": 0, "current": ""}
        self._wake = threading.Event()
        self._measure_wanted = False
        self._worker: Optional[threading.Thread] = None

    # ----- tools -------------------------------------------------------------

    @staticmethod
    def _available(command: Optional[str]) -> Optional[str]:
        if not command:
            return None
        if os.path.isfile(command):
            return command
        return shutil.which(command)

    def tools(self) -> tuple:
        """(ffmpeg, ffprobe) paths, None for one that isn't installed."""
        return self._available(self._ffmpeg()), self._available(self._ffprobe())

    def _call(self, command: list, timeout: float):
        """Run an ffmpeg tool at low priority: leveling shares the machine
        with the media server, which may be transcoding."""
        kwargs = {"capture_output": True, "text": True, "timeout": timeout,
                  "stdin": subprocess.DEVNULL, "encoding": "utf-8", "errors": "replace"}
        if sys.platform.startswith("win"):
            kwargs["creationflags"] = 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS
        else:
            nice = shutil.which("nice")
            if nice:
                command = [nice, "-n", "10"] + list(command)
        return self._run(command, **kwargs)

    def probe(self, path: str) -> dict:
        _ffmpeg, ffprobe = self.tools()
        if not ffprobe:
            raise LoudnessError("ffprobe isn't installed")
        result = self._call(probe_command(ffprobe, path), timeout=60)
        if result.returncode != 0:
            raise LoudnessError("ffprobe couldn't read the file")
        return parse_probe(result.stdout)

    def measure_file(self, path: str, duration: Optional[float] = None) -> Measurement:
        ffmpeg, _ffprobe = self.tools()
        if not ffmpeg:
            return Measurement(error="ffmpeg isn't installed")
        timeout = max(120.0, (duration or 0) * 3)
        try:
            result = self._call(measure_command(ffmpeg, path), timeout=timeout)
        except subprocess.TimeoutExpired:
            return Measurement(error="measuring took too long")
        if result.returncode != 0:
            return Measurement(error="ffmpeg couldn't read the audio")
        return parse_loudnorm(result.stderr)

    # ----- settings ----------------------------------------------------------

    def target(self, db=None) -> float:
        own = db is None
        db = db or self._sessions()
        try:
            setting = db.query(self._models.Setting).first()
            return normalize_target(getattr(setting, "loudness_target", None) if setting else None)
        finally:
            if own:
                db.close()

    def set_target(self, value) -> float:
        target = normalize_target(value)
        db = self._sessions()
        try:
            setting = db.query(self._models.Setting).first()
            if not setting:
                setting = self._models.Setting()
                db.add(setting)
            setting.loudness_target = target
            db.commit()
        finally:
            db.close()
        return target

    # ----- records -----------------------------------------------------------

    def _all_prerolls(self, db) -> list:
        """Every preroll, categories loaded in one go (deciding which are
        NeXroll's own looks at them for each one)."""
        Preroll = self._models.Preroll
        query = db.query(Preroll)
        try:
            from sqlalchemy.orm import selectinload
            query = query.options(selectinload(Preroll.category), selectinload(Preroll.categories))
        except Exception:
            pass
        return query.all()

    def _rows_by_preroll(self, db) -> dict:
        Loudness = self._models.PrerollLoudness
        return {row.preroll_id: row for row in db.query(Loudness).filter(Loudness.preroll_id.isnot(None))}

    def _row_for(self, db, preroll_id: int):
        Loudness = self._models.PrerollLoudness
        row = db.query(Loudness).filter(Loudness.preroll_id == preroll_id).first()
        if row is None:
            row = Loudness(preroll_id=preroll_id)
            db.add(row)
            db.flush()
        return row

    @staticmethod
    def _fresh(row, path: str) -> bool:
        """The row's figures belong to the file at ``path`` as it is now."""
        if row is None or row.file_size is None or row.file_mtime is None:
            return False
        if _norm(row.file_path) != _norm(path):
            return False
        try:
            size, mtime = file_signature(path)
        except OSError:
            return False
        return row.file_size == size and abs(row.file_mtime - mtime) <= MTIME_SLACK_SECONDS

    def _leveled_state(self, row, path: Optional[str]) -> str:
        """For a leveled row: 'intact' (the file is what NeXroll wrote),
        'moved' (same file, new path or date: the row was updated), 'changed'
        (something replaced it), 'missing' (no file, perhaps a share that is
        offline) or 'lost' (the kept original is gone)."""
        if not row.original_path or not os.path.isfile(row.original_path):
            return "lost"
        if not path or not os.path.isfile(path):
            return "missing"
        if self._fresh(row, path):
            return "intact"
        try:
            size, mtime = file_signature(path)
        except OSError:
            return "missing"
        if row.file_size == size and row.leveled_hash and sha256_file(path) == row.leveled_hash:
            row.file_path, row.file_mtime = path, mtime
            return "moved"
        return "changed"

    @staticmethod
    def _clear_leveled(row) -> None:
        row.original_path = None
        row.original_size = None
        row.original_hash = None
        row.original_lufs = None
        row.original_peak = None
        row.leveled_at = None
        row.leveled_hash = None
        row.target_lufs = None
        row.gain_db = None
        row.limited = False

    def _trash_original(self, row, name: str, why: str) -> None:
        """Move a kept original to the Trash, where it can be restored for a
        while as '<name> (original sound)' beside where the preroll was."""
        original = row.original_path
        if original and os.path.isfile(original):
            preroll_path = self._resolve(row.file_path) if row.file_path else None
            back_to = restore_name_for(preroll_path or original)
            moved = None
            if self._trash:
                try:
                    moved = self._trash(original, {
                        "original_path": back_to,
                        "filename": os.path.basename(back_to),
                        "display_name": f"{name} (original sound)",
                        "reason": "loudness_original",
                    })
                except OSError as exc:
                    self._log(f"[LOUDNESS] Couldn't move the original of '{name}' to the Trash: {exc}")
                    return
            else:
                _remove_quietly(original)
            if moved is not None or not self._trash:
                self._event("INFO", f"Sound correction: the original sound of '{name}' went to the Trash ({why})")
            try:
                os.rmdir(os.path.dirname(original))  # only if that was the last one
            except OSError:
                pass
        self._clear_leveled(row)

    def maintenance(self) -> dict:
        """Look after kept originals: one whose preroll is gone, or whose
        leveled file something else replaced, goes to the Trash."""
        stats = {"orphans": 0, "changed": 0, "lost": 0, "moved": 0}
        with self._files:
            return self._maintenance(stats)

    def _maintenance(self, stats: dict) -> dict:
        db = self._sessions()
        try:
            prerolls = {p.id: p for p in self._all_prerolls(db)}
            for row in db.query(self._models.PrerollLoudness).all():
                preroll = prerolls.get(row.preroll_id) if row.preroll_id is not None else None
                if preroll is None:
                    if row.original_path:
                        name = os.path.basename(row.file_path or row.original_path)
                        self._trash_original(row, os.path.splitext(name)[0], "its preroll was removed")
                        stats["orphans"] += 1
                    db.delete(row)
                    continue
                if not row.original_path:
                    continue
                name = preroll.display_name or preroll.filename or f"#{preroll.id}"
                state = self._leveled_state(row, self._resolve(preroll.path))
                if state == "moved":
                    stats["moved"] += 1
                elif state == "changed":
                    self._trash_original(row, name, "the file changed after leveling")
                    row.file_size = None  # measure it again
                    stats["changed"] += 1
                elif state == "lost":
                    self._log(f"[LOUDNESS] The kept original of '{name}' is gone; it can't be restored")
                    self._clear_leveled(row)
                    stats["lost"] += 1
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return stats

    # ----- measuring ---------------------------------------------------------

    def _measure_row(self, db, preroll, path: str):
        """Measure ``path`` into the preroll's row. The row's figures are kept
        only if the file didn't change while it was measured."""
        row = self._row_for(db, preroll.id)
        try:
            before = file_signature(path)
        except OSError:
            row.error, row.measured_at = "the file is missing", utcnow()
            return row
        try:
            info = self.probe(path)
        except (LoudnessError, subprocess.TimeoutExpired, OSError) as exc:
            info, error = None, str(exc) if isinstance(exc, LoudnessError) else "ffprobe couldn't read the file"
        else:
            error = None if info["audio"] else "the file has no audio track"
        measured = Measurement(error=error) if error else self.measure_file(path, info["duration"])
        try:
            after = file_signature(path)
        except OSError:
            after = None
        if after != before:
            return row  # changed underneath; the next pass measures it again
        row.file_path = path
        row.file_size, row.file_mtime = before
        row.lufs, row.peak, row.lra = measured.lufs, measured.peak, measured.lra
        row.silent, row.error = bool(measured.silent), measured.error
        row.measured_at = utcnow()
        return row

    def _measurable(self, preroll) -> Optional[str]:
        if self._excluded_reason(preroll):
            return None
        path = self._resolve(preroll.path) if preroll.path else None
        return path if path and os.path.isfile(path) else None

    def measure_preroll(self, preroll_id: int) -> Optional[dict]:
        """Measure one preroll now (the edit dialog), unless it already is."""
        if not self.tools()[0]:
            return self.item(preroll_id)
        # A level job may hold the files for minutes (waiting on Plex); the
        # dialog then shows what is known rather than hang.
        if not self._files.acquire(timeout=5):
            return self.item(preroll_id)
        db = self._sessions()
        try:
            preroll = db.get(self._models.Preroll, preroll_id)
            path = self._measurable(preroll) if preroll is not None else None
            if path and not self._fresh(self._rows_by_preroll(db).get(preroll_id), path):
                self._measure_row(db, preroll, path)
                db.commit()
        finally:
            db.close()
            self._files.release()
        return self.item(preroll_id)

    def measure_pending(self) -> int:
        """Measure every preroll without current figures. Stops early while a
        level or restore job runs (it measures its own files)."""
        if not self.tools()[0]:
            return 0
        db = self._sessions()
        try:
            rows = self._rows_by_preroll(db)
            todo = []
            for preroll in self._all_prerolls(db):
                path = self._measurable(preroll)
                if path and not self._fresh(rows.get(preroll.id), path):
                    todo.append(preroll.id)
        finally:
            db.close()
        with self._gate:
            self._measuring = {"running": bool(todo), "total": len(todo), "done": 0, "current": ""}
        measured = 0
        try:
            for preroll_id in todo:
                if self._job.running:
                    break
                db = self._sessions()
                self._files.acquire()
                try:
                    preroll = db.get(self._models.Preroll, preroll_id)
                    path = self._measurable(preroll) if preroll else None
                    if path:
                        with self._gate:
                            self._measuring["current"] = preroll.display_name or preroll.filename or ""
                        if not self._fresh(self._rows_by_preroll(db).get(preroll_id), path):
                            self._measure_row(db, preroll, path)
                            db.commit()
                            measured += 1
                except Exception as exc:
                    db.rollback()
                    self._log(f"[LOUDNESS] Measuring preroll {preroll_id} failed: {exc}")
                finally:
                    db.close()
                    self._files.release()
                with self._gate:
                    self._measuring["done"] += 1
        finally:
            with self._gate:
                self._measuring = {"running": False, "total": 0, "done": 0, "current": ""}
        return measured

    def request_measuring(self) -> None:
        """Start the measuring pass in the background (a pass already running
        picks up everything there is)."""
        with self._gate:
            if self._measuring["running"]:
                return
        self._measure_wanted = True
        self._wake.set()

    def measuring_status(self) -> dict:
        with self._gate:
            return dict(self._measuring)

    def start_worker(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._worker_loop, daemon=True, name="loudness")
        self._worker.start()

    def _worker_loop(self) -> None:
        self._wake.wait(WORKER_START_DELAY_SECONDS)
        while True:
            self._wake.clear()
            try:
                if not self._job.running:
                    self.maintenance()
                if self._measure_wanted and not self._job.running:
                    self._measure_wanted = False
                    self.measure_pending()
            except Exception as exc:
                self._log(f"[LOUDNESS] Background pass failed: {exc}")
            self._wake.wait(WORKER_IDLE_SECONDS)

    # ----- what the page shows ------------------------------------------------

    @staticmethod
    def _level_blocker(preroll, path: Optional[str], ffmpeg_ok: bool) -> tuple:
        """(None, None) when this preroll can be leveled, else ('skipped' for
        a file NeXroll leaves alone, 'failed' for a problem, and why)."""
        if not getattr(preroll, "managed", True):
            return "skipped", "It is outside NeXroll's preroll folder, and NeXroll doesn't change files there."
        if not path or not os.path.isfile(path):
            return "failed", "The file is missing."
        suffix = os.path.splitext(path)[1].lower()
        if suffix not in LEVELABLE_SUFFIXES:
            label = suffix.lstrip(".").upper() or "These"
            return "skipped", f"{label} files can't be leveled yet (MP4, M4V, MOV, MKV and TS can)."
        if not ffmpeg_ok:
            return "failed", "ffmpeg isn't installed."
        return None, None

    def _item(self, preroll, row, path: Optional[str], target: float, ffmpeg_ok: bool) -> dict:
        fresh = bool(path) and self._fresh(row, path)
        leveled = bool(row is not None and row.original_path)
        measured = fresh and row is not None and row.measured_at is not None
        lufs = row.lufs if measured else None
        silent = bool(row.silent) if measured else False
        error = row.error if measured else None
        status = classify(lufs, silent, target) if measured and not error else None
        if not path or not os.path.isfile(path):
            status = "missing"
        elif error:
            status = "error"
        elif status is None:
            status = "unmeasured"
        _kind, blocker = self._level_blocker(preroll, path, ffmpeg_ok)
        return {
            "preroll_id": preroll.id,
            "status": status,
            "lufs": lufs,
            "peak": row.peak if measured else None,
            "lra": row.lra if measured else None,
            "silent": silent,
            "error": error,
            "difference": round(lufs - target, 1) if lufs is not None else None,
            "leveled": leveled,
            "original_lufs": row.original_lufs if leveled else None,
            "leveled_target": row.target_lufs if leveled else None,
            "gain_db": row.gain_db if leveled else None,
            "limited": bool(row.limited) if leveled else False,
            "managed": bool(getattr(preroll, "managed", True)),
            "can_level": blocker is None and status not in ("silent", "error", "missing"),
            "cannot_level": blocker,
        }

    def item(self, preroll_id: int) -> Optional[dict]:
        db = self._sessions()
        try:
            preroll = db.get(self._models.Preroll, preroll_id)
            if preroll is None:
                return None
            reason = self._excluded_reason(preroll)
            if reason:
                return {"preroll_id": preroll_id, "status": "excluded", "excluded": reason,
                        "can_level": False, "cannot_level": reason, "leveled": False}
            path = self._resolve(preroll.path) if preroll.path else None
            row = self._rows_by_preroll(db).get(preroll_id)
            ffmpeg, ffprobe = self.tools()
            ffmpeg_ok = bool(ffmpeg and ffprobe)
            item = self._item(preroll, row, path, self.target(db), ffmpeg_ok)
            item["target"] = self.target(db)
            return item
        finally:
            db.close()

    def summary(self) -> dict:
        ffmpeg, ffprobe = self.tools()
        ffmpeg_ok = bool(ffmpeg and ffprobe)
        db = self._sessions()
        try:
            target = self.target(db)
            rows = self._rows_by_preroll(db)
            items, excluded = [], 0
            counts = {"loud": 0, "quiet": 0, "ok": 0, "silent": 0, "unmeasured": 0,
                      "error": 0, "missing": 0, "leveled": 0}
            for preroll in self._all_prerolls(db):
                if self._excluded_reason(preroll):
                    excluded += 1
                    continue
                path = self._resolve(preroll.path) if preroll.path else None
                item = self._item(preroll, rows.get(preroll.id), path, target, ffmpeg_ok)
                counts[item["status"]] = counts.get(item["status"], 0) + 1
                if item["leveled"]:
                    counts["leveled"] += 1
                items.append(item)
        finally:
            db.close()
        return {
            "target": target,
            "default_target": DEFAULT_TARGET,
            "target_min": TARGET_MIN,
            "target_max": TARGET_MAX,
            "tolerance": ON_TARGET_LU,
            "peak_ceiling": PEAK_CEILING,
            "ffmpeg": ffmpeg_ok,
            "excluded": excluded,
            "counts": counts,
            "items": items,
            "measuring": self.measuring_status(),
            "job": self.job_status(),
        }

    # ----- level and restore -------------------------------------------------

    def job_status(self) -> dict:
        with self._gate:
            return self._job.public()

    def cancel_job(self) -> dict:
        with self._gate:
            if self._job.running:
                self._job.cancel = True
            return self._job.public()

    def start_job(self, action: str, preroll_ids: Iterable[int], wait: bool = False) -> dict:
        """Start leveling ('level') or restoring ('restore') these prerolls.
        One job at a time; ``started`` is False when one is running."""
        if action not in ("level", "restore"):
            raise ValueError(f"unknown action {action!r}")
        ids = []
        for value in preroll_ids or []:
            try:
                number = int(value)
            except (TypeError, ValueError):
                continue
            if number not in ids:
                ids.append(number)
        target = self.target()
        with self._gate:
            if self._job.running:
                return dict(self._job.public(), started=False)
            self._job = _Job(running=True, action=action, target=target, total=len(ids),
                             started_at=time.time())
        thread = threading.Thread(target=self._run_job, args=(action, ids, target),
                                  daemon=True, name="loudness-job")
        thread.start()
        if wait:
            thread.join()
        return dict(self.job_status(), started=True)

    def _job_update(self, **fields) -> None:
        with self._gate:
            for key, value in fields.items():
                setattr(self._job, key, value)

    def _cancelled(self) -> bool:
        with self._gate:
            return self._job.cancel

    def _run_job(self, action: str, ids: list, target: float) -> None:
        try:
            for preroll_id in ids:
                if self._cancelled():
                    break
                try:
                    with self._files:
                        if action == "level":
                            result = self.level_preroll(preroll_id, target)
                        else:
                            result = self.restore_preroll(preroll_id)
                except Exception as exc:  # one file must never end the job
                    self._log(f"[LOUDNESS] {action} of preroll {preroll_id} failed: {exc}")
                    result = {"id": preroll_id, "name": f"#{preroll_id}", "status": "failed",
                              "message": f"Something went wrong: {exc}"}
                with self._gate:
                    self._job.results.append(result)
                    self._job.done += 1
                    self._job.current = ""
                    self._job.waiting = None
        finally:
            job = self.job_status()
            counts = job["counts"]
            done = counts.get("leveled", 0) + counts.get("restored", 0)
            if job["total"]:
                verb = "Leveled" if action == "level" else "Restored"
                summary = f"{verb} {_plural(done, 'preroll')}"
                extra = [f"{counts[k]} {k}" for k in ("skipped", "failed") if counts.get(k)]
                if job["cancelling"]:
                    extra.append("stopped early")
                if action == "level":
                    summary += f" to {target:g} LUFS"
                self._event("WARNING" if counts.get("failed") else "INFO",
                            f"Sound correction: {summary}" + (f" ({', '.join(extra)})" if extra else ""))
            self._job_update(running=False, current="", waiting=None, finished_at=time.time())
            self.request_measuring()

    def _wait_for_quiet(self) -> Optional[str]:
        """None once no Plex playback is in its prerolls, else why not."""
        waited = 0.0
        while True:
            if self._cancelled():
                return "Stopped before this file was changed."
            try:
                count = int(self._blocked_by_playback() or 0)
            except Exception:
                count = 0
            if not count:
                self._job_update(waiting=None)
                return None
            if waited >= PLAYBACK_MAX_WAIT_SECONDS:
                self._job_update(waiting=None)
                return "Plex kept playing prerolls for 30 minutes; try again later."
            self._job_update(waiting=(f"Waiting for Plex: {_plural(count, 'playback')} "
                                      f"{'is' if count == 1 else 'are'} in {'its' if count == 1 else 'their'} prerolls."))
            self._sleep(PLAYBACK_POLL_SECONDS)
            waited += PLAYBACK_POLL_SECONDS

    @staticmethod
    def _result(preroll_id: int, name: str, status: str, message: str, **extra) -> dict:
        result = {"id": preroll_id, "name": name, "status": status, "message": message}
        result.update(extra)
        return result

    def level_preroll(self, preroll_id: int, target: Optional[float] = None) -> dict:
        target = normalize_target(self.target() if target is None else target)
        db = self._sessions()
        temp = None
        new_original = None
        name = f"#{preroll_id}"
        try:
            preroll = db.get(self._models.Preroll, preroll_id)
            if preroll is None:
                return self._result(preroll_id, name, "failed", "It is no longer in the library.")
            name = preroll.display_name or preroll.filename or name
            self._job_update(current=name)
            excluded = self._excluded_reason(preroll)
            if excluded:
                return self._result(preroll_id, name, "skipped", excluded)
            path = self._resolve(preroll.path) if preroll.path else None
            ffmpeg, ffprobe = self.tools()
            kind, blocker = self._level_blocker(preroll, path, bool(ffmpeg and ffprobe))
            if blocker:
                return self._result(preroll_id, name, kind, blocker)

            row = self._row_for(db, preroll.id)
            if row.original_path:
                state = self._leveled_state(row, path)
                if state == "changed":
                    self._trash_original(row, name, "the file changed after leveling")
                elif state == "lost":
                    self._clear_leveled(row)
                elif state == "missing":
                    return self._result(preroll_id, name, "failed", "The file is missing.")
                db.commit()

            leveled_before = bool(row.original_path)
            if leveled_before and row.target_lufs is not None and abs(row.target_lufs - target) < 0.05:
                # Leveling starts from the original, so this would only write
                # the same file again (Select all, Level).
                return self._result(preroll_id, name, "skipped", f"It is already leveled to {target:g} LUFS.",
                                    before=row.lufs)
            source = row.original_path if leveled_before else path
            if leveled_before:
                source_lufs, source_peak, source_silent = row.original_lufs, row.original_peak, False
                if source_lufs is None:
                    measured = self.measure_file(source)
                    if measured.error:
                        return self._result(preroll_id, name, "failed", f"Couldn't measure the original: {measured.error}.")
                    source_lufs, source_peak, source_silent = measured.lufs, measured.peak, measured.silent
            else:
                if not self._fresh(row, path) or row.measured_at is None:
                    self._measure_row(db, preroll, path)
                    db.commit()
                if row.error:
                    return self._result(preroll_id, name, "failed", f"Couldn't measure it: {row.error}.")
                source_lufs, source_peak, source_silent = row.lufs, row.peak, bool(row.silent)
            if source_silent:
                return self._result(preroll_id, name, "skipped", "It has no sound to level.")

            gain, limited = plan_gain(source_lufs, source_peak, target)
            if abs(gain) < MIN_CHANGE_DB:
                if leveled_before:
                    self._job_update(current=name)
                    restored = self._restore_row(db, preroll, row, path, name)
                    if restored["status"] == "restored":
                        restored["message"] = "The original is already at this target, so it was put back."
                    return restored
                if limited:
                    return self._result(preroll_id, name, "skipped",
                                        "Its peaks are already near full scale, so it can't get louder without distortion.",
                                        before=source_lufs)
                return self._result(preroll_id, name, "skipped", "It is already at the target.", before=source_lufs)

            source_info = self.probe(source)
            if not source_info["audio"]:
                return self._result(preroll_id, name, "skipped", "It has no audio track.")
            size = os.path.getsize(source)
            needed = size * (1.1 if leveled_before else 2.2)
            try:
                free = shutil.disk_usage(os.path.dirname(path)).free
            except OSError:
                free = None
            if free is not None and free < needed:
                return self._result(preroll_id, name, "failed", "There isn't enough free space beside the file.")

            temp = temp_path_for(path)
            _remove_quietly(temp)
            timeout = max(300.0, (source_info["duration"] or 0) * 6)
            try:
                result = self._call(level_command(ffmpeg, source, temp, gain, source_info["audio"]), timeout=timeout)
            except subprocess.TimeoutExpired:
                return self._result(preroll_id, name, "failed", "ffmpeg took too long.")
            except OSError as exc:
                return self._result(preroll_id, name, "failed", f"NeXroll can't write beside the file ({exc.strerror or exc}).")
            if result.returncode != 0 or not os.path.isfile(temp):
                detail = (result.stderr or "").strip().splitlines()
                return self._result(preroll_id, name, "failed",
                                    "ffmpeg couldn't write the leveled file" + (f": {detail[-1]}" if detail else "."))
            problem = verify_output(source_info, self.probe(temp))
            if problem:
                return self._result(preroll_id, name, "failed", f"Not replaced: {problem}.")
            after = self.measure_file(temp, source_info["duration"])
            if after.error or after.silent or after.lufs is None:
                return self._result(preroll_id, name, "failed", "Not replaced: the leveled file couldn't be measured.")
            expected = source_lufs + gain
            if abs(after.lufs - expected) > RESULT_TOLERANCE_LU:
                return self._result(preroll_id, name, "failed",
                                    f"Not replaced: it came out at {after.lufs:.1f} LUFS instead of {expected:.1f}.")
            leveled_hash = sha256_file(temp)

            if not leveled_before:
                folder = originals_folder(path, self._prerolls_dir())
                new_original = free_original_path(folder, row.id, os.path.basename(path))
                original_hash = sha256_file(path)
                original_size = os.path.getsize(path)
                try:
                    keep_original(path, new_original)
                except OSError as exc:
                    new_original = None
                    return self._result(preroll_id, name, "failed", f"Couldn't keep the original ({exc.strerror or exc}).")

            stop = self._wait_for_quiet()
            if stop:
                return self._result(preroll_id, name, "skipped" if self._cancelled() else "failed", stop)
            try:
                replace_with_retry(temp, path, sleep=self._sleep)
            except OSError as exc:
                return self._result(preroll_id, name, "failed",
                                    f"The file is in use or can't be replaced ({exc.strerror or exc}); try again later.")
            temp = None
            size_now, mtime_now = file_signature(path)

            if not leveled_before:
                row.original_path = new_original
                row.original_size = original_size
                row.original_hash = original_hash
                row.original_lufs = source_lufs
                row.original_peak = source_peak
                new_original = None  # it belongs to the row now
            row.file_path = path
            row.file_size, row.file_mtime = size_now, mtime_now
            row.lufs, row.peak, row.lra = after.lufs, after.peak, after.lra
            row.silent, row.error, row.measured_at = False, None, utcnow()
            row.leveled_at = utcnow()
            row.leveled_hash = leveled_hash
            row.target_lufs = target
            row.gain_db = gain
            row.limited = limited
            preroll.file_size = size_now
            db.commit()
            message = f"{source_lufs:.1f} to {after.lufs:.1f} LUFS ({gain:+.1f} dB)."
            if limited:
                message += " Its peaks didn't allow it to reach the target."
            return self._result(preroll_id, name, "leveled", message, before=source_lufs,
                                after=after.lufs, gain=gain, limited=limited)
        except LoudnessError as exc:
            db.rollback()
            return self._result(preroll_id, name, "failed", f"{exc}.")
        finally:
            _remove_quietly(temp)
            _remove_quietly(new_original)
            db.close()

    def restore_preroll(self, preroll_id: int) -> dict:
        db = self._sessions()
        try:
            preroll = db.get(self._models.Preroll, preroll_id)
            if preroll is None:
                return self._result(preroll_id, f"#{preroll_id}", "failed", "It is no longer in the library.")
            name = preroll.display_name or preroll.filename or f"#{preroll_id}"
            self._job_update(current=name)
            row = self._rows_by_preroll(db).get(preroll_id)
            if row is None or not row.original_path:
                return self._result(preroll_id, name, "skipped", "It isn't leveled.")
            path = self._resolve(preroll.path) if preroll.path else None
            return self._restore_row(db, preroll, row, path, name)
        finally:
            db.close()

    def _restore_row(self, db, preroll, row, path: Optional[str], name: str) -> dict:
        state = self._leveled_state(row, path)
        if state == "missing":
            return self._result(preroll.id, name, "failed", "The file is missing.")
        if state == "lost":
            self._clear_leveled(row)
            db.commit()
            return self._result(preroll.id, name, "failed", "The kept original is gone, so it can't be put back.")
        if state == "changed":
            return self._result(preroll.id, name, "failed",
                                "The file changed after it was leveled; putting the original back would undo that change.")
        stop = self._wait_for_quiet()
        if stop:
            return self._result(preroll.id, name, "skipped" if self._cancelled() else "failed", stop)
        original = row.original_path
        temp = None
        try:
            try:
                replace_with_retry(original, path, sleep=self._sleep)
            except OSError as exc:
                if isinstance(exc, PermissionError):
                    raise
                # Another volume (the preroll moved since): copy, then swap.
                temp = temp_path_for(path)
                shutil.copy2(original, temp)
                replace_with_retry(temp, path, sleep=self._sleep)
                temp = None
                _remove_quietly(original)
        except OSError as exc:
            _remove_quietly(temp)
            return self._result(preroll.id, name, "failed",
                                f"The file is in use or can't be replaced ({exc.strerror or exc}); try again later.")
        try:
            os.rmdir(os.path.dirname(original))  # only if that was the last one
        except OSError:
            pass
        size_now, mtime_now = file_signature(path)
        before = row.lufs
        row.file_path = path
        row.file_size, row.file_mtime = size_now, mtime_now
        row.lufs, row.peak, row.lra = row.original_lufs, row.original_peak, None
        row.silent, row.error, row.measured_at = False, None, utcnow()
        self._clear_leveled(row)
        preroll.file_size = size_now
        db.commit()
        return self._result(preroll.id, name, "restored",
                            f"Back to its original sound ({row.lufs:.1f} LUFS)." if row.lufs is not None
                            else "Back to its original sound.", before=before, after=row.lufs)

    # ----- for other parts of NeXroll ----------------------------------------

    def original_size(self, db, preroll_id: int) -> Optional[int]:
        """The size of a leveled preroll's original (Community matching by size)."""
        Loudness = self._models.PrerollLoudness
        try:
            row = db.query(Loudness.original_size).filter(Loudness.preroll_id == preroll_id,
                                                          Loudness.original_path.isnot(None)).first()
        except Exception:
            return None
        return row[0] if row and row[0] else None

    def preroll_with_original_hash(self, db, file_hash: str):
        """The preroll whose kept original has this SHA-256 (the upload duplicate
        check: a leveled file no longer hashes like the file that was uploaded)."""
        if not file_hash:
            return None
        Loudness = self._models.PrerollLoudness
        try:
            row = db.query(Loudness).filter(Loudness.original_hash == file_hash,
                                            Loudness.preroll_id.isnot(None)).first()
        except Exception:
            return None
        return db.get(self._models.Preroll, row.preroll_id) if row else None
