"""Library > Loudness (backend/loudness.py).

The unit tests need nothing installed. The rest generate short clips with
ffmpeg and level them for real; they skip where ffmpeg isn't installed (the
Docker image has it).
"""
import ast
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend import loudness, models, preroll_trash
from backend.loudness import LoudnessService, Measurement

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


class TargetAndMathTests(unittest.TestCase):
    def test_target_is_clamped_and_defaults(self):
        self.assertEqual(loudness.normalize_target(None), -24.0)
        self.assertEqual(loudness.normalize_target("abc"), -24.0)
        self.assertEqual(loudness.normalize_target(float("nan")), -24.0)
        self.assertEqual(loudness.normalize_target(-5), loudness.TARGET_MAX)
        self.assertEqual(loudness.normalize_target(-60), loudness.TARGET_MIN)
        self.assertEqual(loudness.normalize_target("-23"), -23.0)

    def test_parse_loudnorm_reads_the_last_json_block(self):
        stderr = ("Input #0 ... {not json}\n[Parsed_loudnorm_0 @ 0x1]\n{\n"
                  '\t"input_i" : "-13.96",\n\t"input_tp" : "-0.48",\n\t"input_lra" : "20.10",\n'
                  '\t"input_thresh" : "-24.4"\n}\n')
        m = loudness.parse_loudnorm(stderr)
        self.assertEqual((m.lufs, m.peak, m.lra, m.silent, m.error), (-13.96, -0.48, 20.1, False, None))

    def test_parse_loudnorm_silence_and_garbage(self):
        silent = loudness.parse_loudnorm('{"input_i" : "-inf", "input_tp" : "-inf", "input_lra" : "0.00"}')
        self.assertTrue(silent.silent)
        self.assertIsNone(silent.lufs)
        self.assertTrue(loudness.parse_loudnorm("no braces here").error)
        self.assertTrue(loudness.parse_loudnorm('{"input_i": "x"}').error)

    def test_plan_gain_turns_down_without_limit(self):
        # BTTJFLX on JB's 9393: -13.96 LUFS, peak -0.48.
        self.assertEqual(loudness.plan_gain(-13.96, -0.48, -24), (-10.0, False))

    def test_plan_gain_caps_a_boost_at_the_peak_ceiling(self):
        # FROM: -32.72 LUFS, peak -9.9: +8.7 asked, +7.9 allowed.
        self.assertEqual(loudness.plan_gain(-32.72, -9.9, -24), (7.9, True))
        # Summer Splash: -33.36, peak -18.5: the full boost fits.
        self.assertEqual(loudness.plan_gain(-33.36, -18.5, -24), (9.4, False))
        # Peaks already at the ceiling: no boost at all.
        self.assertEqual(loudness.plan_gain(-30, -1.0, -24), (0.0, True))

    def test_classify(self):
        self.assertEqual(loudness.classify(-14, False, -24), "loud")
        self.assertEqual(loudness.classify(-33, False, -24), "quiet")
        self.assertEqual(loudness.classify(-24.8, False, -24), "ok")
        self.assertEqual(loudness.classify(None, True, -24), "silent")
        self.assertIsNone(loudness.classify(None, False, -24))


class CommandTests(unittest.TestCase):
    def test_audio_encoders_keep_ac3_and_never_lower_the_bitrate(self):
        args = loudness.audio_codec_args([
            {"codec_name": "aac", "channels": 2, "bit_rate": "320000"},
            {"codec_name": "ac3", "channels": 6, "bit_rate": "448000"},
            {"codec_name": "opus", "channels": 2},
            {"codec_name": "aac", "channels": 2, "bit_rate": "64000"},
        ])
        self.assertEqual(args, ["-c:a:0", "aac", "-b:a:0", "320000",
                                "-c:a:1", "ac3", "-b:a:1", "448000",
                                "-c:a:2", "aac", "-b:a:2", "192000",
                                "-c:a:3", "aac", "-b:a:3", "128000"])

    def test_level_command_maps_no_data_streams(self):
        cmd = loudness.level_command("ffmpeg", "in.mov", "out.mov", -10, [{"codec_name": "aac", "channels": 2}])
        joined = " ".join(cmd)
        self.assertIn("-map 0:v? -map 0:a -map 0:s?", joined)
        self.assertNotIn("0:d", joined)
        self.assertNotIn("-map 0 ", joined + " ")
        self.assertIn("volume=-10.00dB", joined)
        self.assertIn("-c:v copy", joined)
        self.assertEqual(cmd[-3:], ["-f", "mov", "out.mov"])
        self.assertIn("+faststart", cmd)
        mkv = loudness.level_command("ffmpeg", "a.mkv", "b.mkv", 3, [])
        self.assertEqual(mkv[-3:], ["-f", "matroska", "b.mkv"])
        self.assertNotIn("+faststart", mkv)

    def test_verify_output(self):
        source = {"audio": [{}], "video": 1, "duration": 30.0}
        self.assertIsNone(loudness.verify_output(source, {"audio": [{}], "video": 1, "duration": 30.02}))
        self.assertIn("audio", loudness.verify_output(source, {"audio": [], "video": 1, "duration": 30}))
        self.assertIn("video", loudness.verify_output(source, {"audio": [{}], "video": 0, "duration": 30}))
        self.assertIn("runs", loudness.verify_output(source, {"audio": [{}], "video": 1, "duration": 25}))

    def test_paths(self):
        temp = loudness.temp_path_for(os.path.join("x", "Intro.mp4"))
        self.assertTrue(os.path.basename(temp).startswith("."))
        self.assertTrue(temp.endswith(".mp4"))
        self.assertEqual(os.path.basename(loudness.restore_name_for(os.path.join("x", "Intro.mp4"))),
                         "Intro (original sound).mp4")
        root = os.path.abspath("prerolls")
        inside = os.path.join(root, "Holiday", "a.mp4")
        outside = os.path.abspath(os.path.join("elsewhere", "a.mp4"))
        self.assertEqual(loudness.originals_folder(inside, root), os.path.join(root, ".nexroll-originals"))
        self.assertEqual(loudness.originals_folder(outside, root),
                         os.path.join(os.path.dirname(outside), ".nexroll-originals"))

    def test_keep_original_never_writes_over_a_file(self):
        tmp = tempfile.mkdtemp(prefix="nexroll-keep-")
        try:
            source = os.path.join(tmp, "a.mp4")
            Path(source).write_bytes(b"new")
            folder = os.path.join(tmp, ".nexroll-originals")
            os.makedirs(folder)
            theirs = os.path.join(folder, "1-a.mp4")
            Path(theirs).write_bytes(b"old")
            with self.assertRaises(FileExistsError):
                loudness.keep_original(source, theirs)
            # Where links aren't possible the copy must not write over it either.
            with mock.patch.object(loudness.os, "link", side_effect=OSError("no links here")):
                with self.assertRaises(FileExistsError):
                    loudness.keep_original(source, theirs)
            self.assertEqual(Path(theirs).read_bytes(), b"old")
            free = loudness.free_original_path(folder, 1, "a.mp4")
            self.assertEqual(os.path.basename(free), "1-2-a.mp4")
            Path(free).write_bytes(b"also taken")
            self.assertEqual(os.path.basename(loudness.free_original_path(folder, 1, "a.mp4")), "1-3-a.mp4")
            self.assertEqual(os.path.basename(loudness.free_original_path(folder, 2, "a.mp4")), "2-a.mp4")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def _make_clip(path, volume_db, seconds=3, timecode=False, silent=False):
    audio = "anullsrc=r=48000:cl=stereo" if silent else "sine=frequency=440:sample_rate=48000"
    cmd = [FFMPEG, "-hide_banner", "-v", "error", "-nostdin", "-y",
           "-f", "lavfi", "-i", f"color=c=navy:s=160x90:r=25:d={seconds}",
           "-f", "lavfi", "-i", f"{audio}:d={seconds}" if not silent else audio,
           "-t", str(seconds), "-map", "0:v", "-map", "1:a",
           "-af", f"volume={volume_db}dB,aformat=channel_layouts=stereo",
           "-c:v", "mpeg4", "-c:a", "aac", "-b:a", "128k"]
    if timecode:
        cmd += ["-timecode", "01:00:00:00"]
    cmd.append(path)
    subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, capture_output=True)


def _streams(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", path],
                         capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
    return [s["codec_type"] for s in json.loads(out).get("streams", [])]


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg is not installed")
class LevelingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexroll-loudness-")
        self.root = os.path.join(self.tmp, "Prerolls")
        os.makedirs(os.path.join(self.root, "Default"))
        self.engine = create_engine(f"sqlite:///{os.path.join(self.tmp, 'db.sqlite')}",
                                    connect_args={"check_same_thread": False})
        models.Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.blocked = []
        self.sleeps = []
        self.events = []
        self.service = self._service()

    def tearDown(self):
        self.engine.dispose()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _service(self, **overrides):
        options = dict(
            session_factory=self.Session, models=models,
            ffmpeg=lambda: FFMPEG, ffprobe=lambda: FFPROBE,
            resolve_path=lambda p: p, prerolls_dir=lambda: self.root,
            blocked_by_playback=lambda: self.blocked.pop(0) if self.blocked else 0,
            excluded_reason=lambda p: "made by NeXroll" if (p.filename or "").startswith("coming_soon") else None,
            trash=lambda path, meta: preroll_trash.move_to_trash(path, self.root, self.tmp, metadata=meta),
            event=lambda level, message: self.events.append((level, message)),
            sleep=self.sleeps.append,
        )
        options.update(overrides)
        return LoudnessService(**options)

    def _add(self, name, volume_db=0, managed=True, **clip):
        path = os.path.join(self.root, "Default", name)
        _make_clip(path, volume_db, **clip)
        db = self.Session()
        try:
            preroll = models.Preroll(filename=name, display_name=name, path=path, managed=managed,
                                     file_size=os.path.getsize(path))
            db.add(preroll)
            db.commit()
            return preroll.id, path
        finally:
            db.close()

    def _row(self, preroll_id):
        db = self.Session()
        try:
            return db.query(models.PrerollLoudness).filter_by(preroll_id=preroll_id).first()
        finally:
            db.close()

    def _rows(self):
        db = self.Session()
        try:
            return [row.preroll_id for row in db.query(models.PrerollLoudness).all()]
        finally:
            db.close()

    def _set_target(self, value):
        self.service.set_target(value)

    def _level(self, *ids):
        job = self.service.start_job("level", ids, wait=True)
        return self.service.job_status()["results"] if job["started"] else None

    def _restore(self, *ids):
        self.service.start_job("restore", ids, wait=True)
        return self.service.job_status()["results"]

    def test_measure_then_level_a_loud_preroll_and_restore_it(self):
        loud_id, loud = self._add("Loud.mp4", volume_db=12)
        quiet_id, _quiet = self._add("Quiet.mp4", volume_db=-14)
        summary = self.service.summary()
        self.assertEqual({i["status"] for i in summary["items"]}, {"unmeasured"})
        self.assertEqual(self.service.measure_pending(), 2)
        statuses = {i["preroll_id"]: i["status"] for i in self.service.summary()["items"]}
        self.assertEqual(statuses, {loud_id: "loud", quiet_id: "quiet"})

        original_hash = loudness.sha256_file(loud)
        before = self._row(loud_id).lufs
        result, = self._level(loud_id)
        self.assertEqual(result["status"], "leveled", result)
        self.assertAlmostEqual(result["after"], -24, delta=1.0)

        row = self._row(loud_id)
        self.assertAlmostEqual(row.lufs, -24, delta=1.0)
        self.assertEqual(row.original_lufs, before)
        self.assertEqual(row.original_hash, original_hash)
        self.assertTrue(row.original_path.startswith(os.path.join(self.root, ".nexroll-originals")))
        self.assertEqual(loudness.sha256_file(row.original_path), original_hash)
        self.assertEqual(loudness.sha256_file(loud), row.leveled_hash)
        self.assertEqual(_streams(loud), ["video", "audio"])
        db = self.Session()
        self.assertEqual(db.get(models.Preroll, loud_id).file_size, os.path.getsize(loud))
        db.close()
        item = self.service.item(loud_id)
        self.assertEqual((item["status"], item["leveled"]), ("ok", True))
        # No leveling leftovers beside the file.
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, "Default"))), ["Loud.mp4", "Quiet.mp4"])

        result, = self._restore(loud_id)
        self.assertEqual(result["status"], "restored", result)
        self.assertEqual(loudness.sha256_file(loud), original_hash)
        row = self._row(loud_id)
        self.assertIsNone(row.original_path)
        self.assertEqual(row.lufs, before)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".nexroll-originals")))
        self.assertEqual(self.service.item(loud_id)["status"], "loud")

    def test_an_original_already_in_the_folder_is_never_written_over(self):
        # Another NeXroll on the same folder, or a database restored from before
        # a level, numbers its rows from 1 too: the file it kept must survive.
        loud_id, loud = self._add("Loud.mp4", volume_db=12)
        self.service.measure_pending()
        original_hash = loudness.sha256_file(loud)
        folder = os.path.join(self.root, ".nexroll-originals")
        os.makedirs(folder)
        theirs = os.path.join(folder, f"{self._row(loud_id).id}-Loud.mp4")
        Path(theirs).write_bytes(b"another database's original")

        result, = self._level(loud_id)
        self.assertEqual(result["status"], "leveled", result)
        self.assertEqual(Path(theirs).read_bytes(), b"another database's original")
        row = self._row(loud_id)
        self.assertNotEqual(row.original_path, theirs)
        self.assertEqual(loudness.sha256_file(row.original_path), original_hash)

        result, = self._restore(loud_id)
        self.assertEqual(result["status"], "restored", result)
        self.assertEqual(loudness.sha256_file(loud), original_hash)
        self.assertEqual(os.listdir(folder), [os.path.basename(theirs)])

    def test_leveling_again_starts_from_the_original(self):
        # About -17.8 LUFS: inside the target range, so it can be a target.
        preroll_id, path = self._add("Promo.mp4", volume_db=4)
        original_hash = loudness.sha256_file(path)
        self._level(preroll_id)
        first_original = self._row(preroll_id).original_path
        self._set_target(-20)
        result, = self._level(preroll_id)
        self.assertEqual(result["status"], "leveled", result)
        row = self._row(preroll_id)
        self.assertAlmostEqual(row.lufs, -20, delta=1.0)
        self.assertEqual(row.original_path, first_original)
        self.assertEqual(loudness.sha256_file(first_original), original_hash)
        self.assertEqual(len(os.listdir(os.path.dirname(first_original))), 1)
        # A target at the original's own loudness puts the original back.
        self._set_target(row.original_lufs)
        result, = self._level(preroll_id)
        self.assertEqual(result["status"], "restored", result)
        self.assertEqual(loudness.sha256_file(path), original_hash)

    def test_quiet_preroll_is_boosted_and_already_leveled_is_skipped(self):
        preroll_id, _path = self._add("Soft.mp4", volume_db=-12)
        result, = self._level(preroll_id)
        self.assertEqual(result["status"], "leveled", result)
        self.assertGreater(result["gain"], 0)
        again, = self._level(preroll_id)
        self.assertEqual(again["status"], "skipped")

    def test_files_with_a_timecode_track_level(self):
        # `-map 0` copied such a track into MP4 and failed the whole file. The
        # muxer may write a timecode of its own from the metadata; that's fine.
        for name in ("Studio.mov", "Studio.mp4"):
            with self.subTest(name=name):
                preroll_id, path = self._add(name, volume_db=10, timecode=True)
                self.assertIn("data", _streams(path))
                result, = self._level(preroll_id)
                self.assertEqual(result["status"], "leveled", result)
                self.assertEqual(_streams(path)[:2], ["video", "audio"])

    def test_silent_unmanaged_unsupported_and_excluded_are_left_alone(self):
        silent_id, silent = self._add("Silent.mp4", silent=True)
        external_id, external = self._add("External.mp4", volume_db=10, managed=False)
        made_id, made = self._add("coming_soon_grid.mp4", volume_db=10)
        avi_path = os.path.join(self.root, "Default", "Old.avi")
        subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "color=s=160x90:d=2",
                        "-f", "lavfi", "-i", "sine=d=2", "-shortest", "-c:v", "mpeg4", "-c:a", "pcm_s16le", avi_path],
                       check=True, capture_output=True, stdin=subprocess.DEVNULL)
        db = self.Session()
        avi = models.Preroll(filename="Old.avi", path=avi_path, managed=True)
        db.add(avi)
        db.commit()
        avi_id = avi.id
        db.close()
        hashes = {p: loudness.sha256_file(p) for p in (silent, external, made, avi_path)}

        results = {r["id"]: r for r in self._level(silent_id, external_id, made_id, avi_id)}
        self.assertEqual({r["status"] for r in results.values()}, {"skipped"})
        self.assertIn("no sound", results[silent_id]["message"])
        self.assertIn("outside", results[external_id]["message"])
        self.assertIn("NeXroll", results[made_id]["message"])
        self.assertIn("AVI", results[avi_id]["message"])
        for path, digest in hashes.items():
            self.assertEqual(loudness.sha256_file(path), digest)
        # Excluded prerolls aren't listed; an external one is measured but can't be leveled.
        self.service.measure_pending()
        items = {i["preroll_id"]: i for i in self.service.summary()["items"]}
        self.assertNotIn(made_id, items)
        self.assertEqual(items[external_id]["status"], "loud")
        self.assertFalse(items[external_id]["can_level"])
        self.assertEqual(items[silent_id]["status"], "silent")

    def test_deleting_a_leveled_preroll_sends_its_original_to_the_trash(self):
        preroll_id, path = self._add("Gone.mp4", volume_db=10)
        original_hash = loudness.sha256_file(path)
        self._level(preroll_id)
        original = self._row(preroll_id).original_path
        db = self.Session()
        db.delete(db.get(models.Preroll, preroll_id))
        db.commit()
        db.close()
        self.assertEqual(self._rows(), [None])
        stats = self.service.maintenance()
        self.assertEqual(stats["orphans"], 1)
        self.assertFalse(os.path.exists(original))
        self.assertFalse(os.path.exists(os.path.dirname(original)), "the emptied originals folder goes too")
        self.assertEqual(self._rows(), [])
        entry, = preroll_trash.list_trash(self.root, self.tmp)
        self.assertEqual(entry["original_path"], os.path.join(self.root, "Default", "Gone (original sound).mp4"))
        self.assertEqual(loudness.sha256_file(entry["trashed_path"]), original_hash)
        # Deleting a preroll that was only measured leaves nothing behind.
        other_id, _ = self._add("Plain.mp4", volume_db=0)
        self.service.measure_pending()
        db = self.Session()
        db.delete(db.get(models.Preroll, other_id))
        db.commit()
        self.assertEqual(db.query(models.PrerollLoudness).count(), 0)
        db.close()

    def test_a_file_replaced_after_leveling_gives_up_its_original(self):
        preroll_id, path = self._add("Swap.mp4", volume_db=10)
        self._level(preroll_id)
        original = self._row(preroll_id).original_path
        _make_clip(path, volume_db=-3, seconds=4)
        stats = self.service.maintenance()
        self.assertEqual(stats["changed"], 1)
        self.assertFalse(os.path.exists(original))
        row = self._row(preroll_id)
        self.assertIsNone(row.original_path)
        self.assertEqual(self.service.item(preroll_id)["status"], "unmeasured")
        self.assertTrue(any("changed after leveling" in m for _l, m in self.events))

    def test_a_moved_leveled_file_keeps_its_original(self):
        preroll_id, path = self._add("Move.mp4", volume_db=10)
        self._level(preroll_id)
        os.makedirs(os.path.join(self.root, "Holiday"))
        moved = os.path.join(self.root, "Holiday", "Move.mp4")
        os.replace(path, moved)
        db = self.Session()
        db.get(models.Preroll, preroll_id).path = moved
        db.commit()
        db.close()
        stats = self.service.maintenance()
        self.assertEqual(stats["moved"], 1)
        self.assertEqual(self._row(preroll_id).file_path, moved)
        result, = self._restore(preroll_id)
        self.assertEqual(result["status"], "restored", result)

    def test_the_swap_waits_for_plex_prerolls(self):
        preroll_id, path = self._add("Wait.mp4", volume_db=10)
        self.blocked[:] = [2, 1, 0]
        result, = self._level(preroll_id)
        self.assertEqual(result["status"], "leveled", result)
        self.assertEqual(self.sleeps, [loudness.PLAYBACK_POLL_SECONDS] * 2)

    def test_cancel_while_waiting_leaves_the_file_untouched(self):
        preroll_id, path = self._add("Busy.mp4", volume_db=10)
        digest = loudness.sha256_file(path)
        service = self._service(blocked_by_playback=lambda: 1,
                                sleep=lambda seconds: service.cancel_job())
        service.start_job("level", [preroll_id], wait=True)
        result, = service.job_status()["results"]
        self.assertEqual(result["status"], "skipped", result)
        self.assertEqual(loudness.sha256_file(path), digest)
        self.assertEqual(os.listdir(os.path.join(self.root, "Default")), ["Busy.mp4"])
        self.assertFalse(os.listdir(os.path.join(self.root, ".nexroll-originals")))
        self.assertIsNone(self._row(preroll_id).original_path)

    def test_a_file_in_use_is_not_changed(self):
        preroll_id, path = self._add("Locked.mp4", volume_db=10)
        digest = loudness.sha256_file(path)
        real_replace = os.replace

        def refuse(src, dst):
            if os.path.normcase(dst) == os.path.normcase(path):
                raise PermissionError(13, "in use")
            return real_replace(src, dst)

        loudness.os.replace = refuse
        try:
            result, = self._level(preroll_id)
        finally:
            loudness.os.replace = real_replace
        self.assertEqual(result["status"], "failed")
        self.assertIn("in use", result["message"])
        self.assertEqual(len(self.sleeps), loudness.REPLACE_TRIES - 1)
        self.assertEqual(loudness.sha256_file(path), digest)
        self.assertEqual(os.listdir(os.path.join(self.root, "Default")), ["Locked.mp4"])
        self.assertFalse(os.listdir(os.path.join(self.root, ".nexroll-originals")))

    def test_helpers_for_duplicates_and_community_matching(self):
        preroll_id, path = self._add("Dupe.mp4", volume_db=10)
        digest, size = loudness.sha256_file(path), os.path.getsize(path)
        self._level(preroll_id)
        db = self.Session()
        try:
            self.assertEqual(self.service.original_size(db, preroll_id), size)
            self.assertEqual(self.service.preroll_with_original_hash(db, digest).id, preroll_id)
            self.assertIsNone(self.service.preroll_with_original_hash(db, "0" * 64))
        finally:
            db.close()

    def test_a_second_job_does_not_start_while_one_runs(self):
        self.service._job.running = True
        status = self.service.start_job("level", [1])
        self.assertFalse(status["started"])


_ROUTES = {"LoudnessTargetRequest", "LoudnessPrerollsRequest", "get_loudness", "set_loudness_target",
           "start_loudness_level", "start_loudness_restore", "get_loudness_job", "cancel_loudness_job",
           "get_preroll_loudness"}


class LoudnessRouteTests(unittest.TestCase):
    """The /loudness routes from main.py on a bare app (main isn't imported)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexroll-loudness-routes-")
        self.engine = create_engine(f"sqlite:///{os.path.join(self.tmp, 'db.sqlite')}",
                                    connect_args={"check_same_thread": False})
        models.Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.file = os.path.join(self.tmp, "Intro.mp4")
        with open(self.file, "wb") as handle:
            handle.write(b"not really a video")
        db = self.Session()
        db.add(models.Preroll(filename="Intro.mp4", path=self.file, managed=True))
        db.commit()
        self.preroll_id = db.query(models.Preroll).first().id
        db.close()
        # No ffmpeg: every route still answers, and leveling says why it can't.
        self.service = LoudnessService(session_factory=self.Session, models=models,
                                       ffmpeg=lambda: None, ffprobe=lambda: None,
                                       resolve_path=lambda p: p, prerolls_dir=lambda: self.tmp)
        app = FastAPI()
        env = dict(app=app, loudness_service=self.service, BaseModel=BaseModel, List=List,
                   Optional=Optional, Query=Query, HTTPException=HTTPException)
        tree = ast.parse((Path(__file__).parents[1] / "backend/main.py").read_text(encoding="utf-8"))
        nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in _ROUTES]
        self.assertEqual({n.name for n in nodes}, _ROUTES)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "<loudness-routes>", "exec"), env)
        self.client = TestClient(app)

    def tearDown(self):
        self.engine.dispose()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_summary_target_and_jobs(self):
        summary = self.client.get("/loudness").json()
        self.assertEqual(summary["target"], -24.0)
        self.assertFalse(summary["ffmpeg"])
        item, = summary["items"]
        self.assertEqual((item["preroll_id"], item["status"], item["can_level"]), (self.preroll_id, "unmeasured", False))
        self.assertEqual(item["cannot_level"], "ffmpeg isn't installed.")

        self.assertEqual(self.client.put("/loudness/target", json={"target": -5}).json(), {"target": -14.0})
        self.assertEqual(self.client.get("/loudness?measure=false").json()["target"], -14.0)

        self.assertEqual(self.client.post("/loudness/level", json={"preroll_ids": []}).status_code, 400)
        started = self.client.post("/loudness/level", json={"preroll_ids": [self.preroll_id, 999]}).json()
        self.assertTrue(started["started"])
        for _ in range(100):
            job = self.client.get("/loudness/job").json()
            if not job["running"]:
                break
            time.sleep(0.05)
        self.assertEqual(job["done"], 2)
        self.assertEqual([r["status"] for r in job["results"]], ["failed", "failed"])
        self.assertIn("ffmpeg", job["results"][0]["message"])
        self.assertIn("no longer in the library", job["results"][1]["message"])
        self.assertEqual(self.client.post("/loudness/job/cancel").json()["running"], False)

        restore = self.client.post("/loudness/restore", json={"preroll_ids": [self.preroll_id]}).json()
        self.assertTrue(restore["started"])

    def test_one_preroll(self):
        item = self.client.get(f"/loudness/prerolls/{self.preroll_id}?measure=true").json()
        self.assertEqual(item["status"], "unmeasured")
        self.assertEqual(item["target"], -24.0)
        self.assertEqual(self.client.get("/loudness/prerolls/999").status_code, 404)


if __name__ == "__main__":
    unittest.main()
