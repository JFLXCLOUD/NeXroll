"""NeX-Up's Video quality setting picks the streams it names (issue #59).

Two bugs kept every trailer at 1080p or below:

- The Settings page saves '2160' for 4K (since 2.2.0); the downloader only
  knew '4k' and fell back to the 1080p format.
- Every quality asked for H.264 first, and YouTube has H.264 only up to
  1080p (its 4K is VP9 or AV1), so even '4k' and 'best' ended at 1080p.

4K and Best available now take an SDR stream above 1080p first (H.264 when
there is one, as on Vimeo, else VP9), and stay on H.264 when a video has
nothing larger. The selections run through yt-dlp's own format selector.
"""

import os

import pytest
import yt_dlp
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import models
from backend.radarr_connector import TRAILER_QUALITIES, TrailerDownloader, normalize_trailer_quality
from tests.test_nexup_option_fixes import load_main

URL = "https://www.youtube.com/watch?v=9DGgkHj7Ov8"


def stream(format_id, vcodec, width, height, tbr):
    return {"format_id": format_id, "url": f"http://127.0.0.1:9/{format_id}", "ext": "mp4",
            "protocol": "https", "vcodec": vcodec, "acodec": "none", "width": width,
            "height": height, "tbr": tbr}


AUDIO = [
    {"format_id": "140", "url": "http://127.0.0.1:9/140", "ext": "m4a", "protocol": "https",
     "vcodec": "none", "acodec": "mp4a.40.2", "abr": 129, "tbr": 129},
    {"format_id": "251", "url": "http://127.0.0.1:9/251", "ext": "webm", "protocol": "https",
     "vcodec": "none", "acodec": "opus", "abr": 135, "tbr": 135},
]
H264 = [stream("135", "avc1.4D401F", 854, 480, 1100), stream("136", "avc1.4D401F", 1280, 720, 2300),
        stream("137", "avc1.640028", 1920, 1080, 4400)]
VP9 = [stream("247", "vp9", 1280, 720, 1800), stream("248", "vp9", 1920, 1080, 3200),
       stream("271", "vp9", 2560, 1440, 9000), stream("313", "vp9", 3840, 2160, 18000)]
AV1 = [stream("399", "av01.0.08M.08", 1920, 1080, 2500), stream("401", "av01.0.12M.08", 3840, 2160, 12000)]

# What YouTube offered for a 4K trailer on December 13, 2026 (trimmed).
YOUTUBE_4K = H264 + VP9 + AV1 + AUDIO


@pytest.fixture(scope="module")
def storage(tmp_path_factory):
    return str(tmp_path_factory.mktemp("trailers"))


@pytest.fixture
def pick(storage):
    def pick(quality, formats):
        """The streams NeX-Up's format string selects, as 'id codec WxH'."""
        fmt = TrailerDownloader(storage, quality, use_cookies=False).get_format_string()
        info = {"id": "9DGgkHj7Ov8", "title": "Trailer", "extractor": "youtube", "extractor_key": "Youtube",
                "webpage_url": URL, "_type": "video", "formats": [dict(f) for f in formats]}
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "format": fmt}) as ydl:
            chosen = ydl.process_ie_result(info, download=False)
        parts = chosen.get("requested_formats") or [chosen]
        return [f"{p['format_id']} {p['vcodec'] if p.get('vcodec') != 'none' else p['acodec']}"
                f"{' %sx%s' % (p['width'], p['height']) if p.get('height') else ''}" for p in parts]
    return pick


@pytest.mark.parametrize("stored, expected", [
    ("2160", "2160"), ("4k", "2160"), ("4K", "2160"), ("2160p", "2160"), (" 4k ", "2160"),
    ("1080", "1080"), ("1080p", "1080"), ("720", "720"), ("720p", "720"), ("best", "best"),
    ("BEST", "best"), ("", "1080"), (None, "1080"), ("8k", "1080"), ("480", "1080"),
])
def test_stored_values_read_as_a_known_quality(storage, stored, expected):
    assert normalize_trailer_quality(stored) == expected
    assert TrailerDownloader(storage, stored, use_cookies=False).quality == expected


def test_every_quality_has_a_format(storage):
    for quality in TRAILER_QUALITIES:
        assert TrailerDownloader(storage, quality, use_cookies=False).get_format_string()


@pytest.mark.parametrize("quality", ["2160", "4k"])
def test_4k_takes_youtubes_vp9_4k(pick, quality):
    # Both values: '2160' is what the page saves, '4k' what it saved before 2.2.0.
    assert pick(quality, YOUTUBE_4K) == ["313 vp9 3840x2160", "140 mp4a.40.2"]


def test_best_available_takes_the_largest_vp9(pick):
    eight_k = stream("571", "vp9", 7680, 4320, 40000)
    assert pick("best", YOUTUBE_4K) == ["313 vp9 3840x2160", "140 mp4a.40.2"]
    assert pick("best", YOUTUBE_4K + [eight_k]) == ["571 vp9 7680x4320", "140 mp4a.40.2"]
    assert pick("2160", YOUTUBE_4K + [eight_k]) == ["313 vp9 3840x2160", "140 mp4a.40.2"]


def test_1080p_and_720p_stay_h264(pick):
    assert pick("1080", YOUTUBE_4K) == ["137 avc1.640028 1920x1080", "140 mp4a.40.2"]
    assert pick("720", YOUTUBE_4K) == ["136 avc1.4D401F 1280x720", "140 mp4a.40.2"]


@pytest.mark.parametrize("quality", ["2160", "best"])
def test_a_video_with_nothing_above_1080p_stays_h264(pick, quality):
    up_to_1080 = H264 + VP9[:2] + AV1[:1] + AUDIO
    assert pick(quality, up_to_1080) == ["137 avc1.640028 1920x1080", "140 mp4a.40.2"]
    assert pick(quality, H264[:1] + AUDIO) == ["135 avc1.4D401F 854x480", "140 mp4a.40.2"]


def test_vp9_is_found_under_either_codec_name(pick):
    vp09 = [stream("313", "vp09.00.51.08", 3840, 2160, 18000)]
    assert pick("2160", H264 + vp09 + AUDIO) == ["313 vp09.00.51.08 3840x2160", "140 mp4a.40.2"]


def test_4k_in_h264_wins_over_vp9(pick):
    # Vimeo serves 4K as H.264, which more players can play than VP9.
    h264_4k = [stream("hls-2160", "avc1.640033", 3840, 2160, 16000)]
    assert pick("2160", H264 + h264_4k + VP9 + AUDIO) == ["hls-2160 avc1.640033 3840x2160", "140 mp4a.40.2"]


def test_4k_only_in_av1_stays_h264(pick):
    # VP9 is the one taken above 1080p; a video with AV1 alone up there keeps H.264.
    assert pick("2160", H264 + AV1 + AUDIO) == ["137 avc1.640028 1920x1080", "140 mp4a.40.2"]


def hdr(format_id, vcodec, width, height, tbr):
    return dict(stream(format_id, vcodec, width, height, tbr), dynamic_range="HDR10")


HDR = [hdr("336", "vp09.02.51.10.01.09.16.09.00", 2560, 1440, 11000),
       hdr("337", "vp09.02.51.10.01.09.16.09.00", 3840, 2160, 22000),
       hdr("701", "av01.0.12M.10.0.110.09.16.09.0", 3840, 2160, 15000)]


@pytest.mark.parametrize("quality", ["2160", "best"])
def test_4k_takes_sdr_over_hdr(pick, quality):
    # Some 4K trailers also come in HDR10 (Tron: Ares, December 2026), which
    # yt-dlp ranks first at the same size. A preroll in HDR looks washed out
    # on an SDR screen, so the SDR stream is taken.
    assert pick(quality, YOUTUBE_4K + HDR) == ["313 vp9 3840x2160", "140 mp4a.40.2"]


def test_hdr_alone_above_1080p_stays_h264(pick):
    assert pick("2160", H264 + VP9[:2] + HDR + AUDIO) == ["137 avc1.640028 1920x1080", "140 mp4a.40.2"]


def test_vp9_4k_without_aac_takes_the_best_audio(pick):
    assert pick("2160", H264[:1] + VP9 + AUDIO[1:]) == ["313 vp9 3840x2160", "251 opus"]


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        session.add(models.Setting(nexup_quality="1080"))
        session.commit()
        yield session


def test_settings_save_4k_as_2160(db):
    from fastapi import Query
    from backend import trailer_language
    env = load_main(db, {"update_nexup_settings"}, Query=Query, os=os, MAX_GENERATED_DURATION=600,
                    QR_MODULE_STYLES={}, trailer_language=trailer_language,
                    normalize_trailer_quality=normalize_trailer_quality)
    with TestClient(env["app"]) as client:
        for sent, stored in (("2160", "2160"), ("4k", "2160"), ("best", "best"), ("720", "720"), ("junk", "1080")):
            assert client.put("/nexup/settings", params={"quality": sent}).status_code == 200
            db.expire_all()
            assert db.query(models.Setting).first().nexup_quality == stored, sent
