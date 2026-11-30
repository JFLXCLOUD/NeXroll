"""A trailer downloaded again gets the new video, not the old file (issue #53).

Delete a trailer while Plex's preroll list still holds it and its file stays
on disk until Plex has a new list (retired_files). A replacement downloaded
in the meantime used the same file name, and yt-dlp keeps a file that is
already there and reports it as downloaded, so the "new" trailer was the old
video. Downloads now take a free name; the old file is left alone, so Plex can
still play it and a failed download can't lose it, and it is deleted once
Plex's list has moved on.

These run yt-dlp's real pipeline (its existing-file checks decide); only the
network transfer is replaced.
"""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yt_dlp
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import community_match, models, nexup_potoken, retired_files
from backend.radarr_connector import TrailerDownloader, free_trailer_stem
from tests.test_nexup_option_fixes import db, load_main  # noqa: F401 (db is a fixture)

URL = "https://www.youtube.com/watch?v=NEWVIDEO001"


class UsableProvider:
    def ensure_running(self):
        return {"usable": True}

    def status(self):
        return {"usable": True}


def video(duration=60):
    return {"id": "NEWVIDEO001", "title": "Season 5 Trailer", "duration": duration, "ext": "mp4",
            "url": "http://127.0.0.1:9/new.mp4", "extractor": "youtube",
            "extractor_key": "Youtube", "webpage_url": URL, "_type": "video"}


async def _no_sleep(*args, **kwargs):
    return None


def download(storage, title, transfer=None, max_duration=0, duration=60, **ids):
    """TrailerDownloader.download_trailer with yt-dlp's real pipeline; only the
    HTTP transfer is replaced (it writes NEW VIDEO unless told otherwise)."""
    def fake_extract(ydl, url, download=True, **kwargs):
        return ydl.process_ie_result(video(duration), download=download)

    def write_new(fd, filename, info_dict):
        Path(filename).write_bytes(b"NEW VIDEO")
        return True

    with patch.object(nexup_potoken, "get_manager", return_value=UsableProvider()), \
            patch.object(TrailerDownloader, "get_cookie_browser", return_value=None), \
            patch("asyncio.sleep", _no_sleep), \
            patch.object(yt_dlp.YoutubeDL, "extract_info", fake_extract), \
            patch("yt_dlp.downloader.http.HttpFD.real_download", transfer or write_new):
        downloader = TrailerDownloader(str(storage), "1080", max_duration=max_duration)
        return asyncio.run(downloader.download_trailer(URL, title, only_provided_url=True, **ids))


def old_file(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"OLD VIDEO")
    return path


def test_a_tv_trailer_downloaded_again_is_the_new_video(tmp_path):
    old = old_file(tmp_path / "tv" / "The_Bear_S05_Trailer_tvdb366924_trailer.mp4")
    result = download(tmp_path, "The Bear S05 Trailer", tvdb_id=366924)
    new = Path(result["path"])
    assert new.read_bytes() == b"NEW VIDEO", "yt-dlp used to hand back the old file as this download"
    assert new.name == "The_Bear_S05_Trailer_tvdb366924_2_trailer.mp4"
    assert old.read_bytes() == b"OLD VIDEO", "the old file is Plex's until it has a new list"


def test_a_movie_trailer_downloaded_again_is_the_new_video(tmp_path):
    old = old_file(tmp_path / "movies" / "Hope_1058424_trailer.mp4")
    new = Path(download(tmp_path, "Hope", tmdb_id=1058424)["path"])
    assert (new.name, new.read_bytes()) == ("Hope_1058424_2_trailer.mp4", b"NEW VIDEO")
    assert old.read_bytes() == b"OLD VIDEO"


def test_a_first_download_keeps_the_usual_name(tmp_path):
    new = Path(download(tmp_path, "Hope", tmdb_id=1058424)["path"])
    assert new.name == "Hope_1058424_trailer.mp4"


def test_a_failed_replacement_is_a_failure_and_keeps_the_old_file(tmp_path):
    old = old_file(tmp_path / "movies" / "Hope_1058424_trailer.mp4")

    def cut_off(fd, filename, info_dict):
        raise yt_dlp.utils.DownloadError("ERROR: unable to download video data: HTTP Error 403: Forbidden")
    result = download(tmp_path, "Hope", transfer=cut_off, tmdb_id=1058424)
    assert not result.get("path"), "it used to report the old file as downloaded"
    assert result["error"] == "SABR_BLOCKED"
    assert old.read_bytes() == b"OLD VIDEO"


def test_a_too_long_replacement_is_reported_as_too_long(tmp_path):
    # yt-dlp writes nothing for a video over the limit; the file search after
    # it rebuilt the old name from the title and found the old trailer.
    old = old_file(tmp_path / "movies" / "Hope_1058424_trailer.mp4")
    result = download(tmp_path, "Hope", max_duration=90, duration=151, tmdb_id=1058424)
    assert result["error"] == "TOO_LONG"
    assert old.read_bytes() == b"OLD VIDEO"


def test_free_names_keep_what_other_code_reads_from_them(tmp_path):
    (tmp_path / "Hope_1058424_trailer.mp4").write_bytes(b"x")
    assert free_trailer_stem(tmp_path, "Hope_1058424_trailer") == "Hope_1058424_2_trailer"
    (tmp_path / "Hope_1058424_2_trailer.webm").write_bytes(b"x")
    assert free_trailer_stem(tmp_path, "Hope_1058424_trailer") == "Hope_1058424_3_trailer", "any container counts"
    assert free_trailer_stem(tmp_path, "Other_99_trailer") == "Other_99_trailer"
    (tmp_path / "Clip_5_trailer.avi").write_bytes(b"x")
    assert free_trailer_stem(tmp_path, "Clip_5_trailer", (".avi",)) == "Clip_5_2_trailer"
    # Community matching still knows these files as NeXroll's own.
    assert community_match.is_nexroll_file(str(tmp_path / "Hope_1058424_2_trailer.mp4"))
    assert community_match.is_nexroll_file(str(tmp_path / "The_Bear_S05_Trailer_tvdb366924_2_trailer.mp4"))
    # ...and storage use counts them (it globs *_trailer.*).
    storage = TrailerDownloader(str(tmp_path / "store"), "1080")
    (storage.movies_path / "Hope_1058424_2_trailer.mp4").write_bytes(b"x" * 2048)
    assert storage.get_storage_usage()["movies_count"] == 1


def test_a_manual_trailer_copied_from_a_file_never_overwrites_one_on_disk(db, tmp_path):
    """Add trailer with a local file, after Delete: it was copied over the old
    file in place, the one Plex's list may still be playing."""
    storage = Path(db.query(models.Setting).first().nexup_storage_path)
    old = old_file(storage / "movies" / "Hope_1058424_trailer.mp4")
    picked = tmp_path / "hope-final-trailer.mp4"
    picked.write_bytes(b"NEW VIDEO")
    env = load_main(db, {"add_manual_trailer"})
    answer = asyncio.run(env["add_manual_trailer"](title="Hope", tmdb_id=1058424, file_path=str(picked), db=db))
    assert answer["success"] is True
    row = db.query(models.ComingSoonTrailer).one()
    assert Path(row.local_path).name == "Hope_1058424_2_trailer.mp4"
    assert Path(row.local_path).read_bytes() == b"NEW VIDEO"
    assert old.read_bytes() == b"OLD VIDEO"


@pytest.fixture
def library(tmp_path):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(engine)
    retired_files.reset()
    with sessionmaker(bind=engine)() as session:
        yield session
    retired_files.reset()
    engine.dispose()


def test_the_old_file_goes_once_plex_has_the_new_list(library, tmp_path):
    """Delete, download again, and Plex moves on: the old file goes, the new one stays."""
    setting = SimpleNamespace(plex_url="http://plex.test", path_mappings=None)
    old = old_file(tmp_path / "tv" / "The_Bear_S05_Trailer_tvdb366924_trailer.mp4")
    kept = retired_files.retire([str(old)], setting, reader=lambda s: str(old))
    assert kept["kept"] == [str(old)]

    new = Path(download(tmp_path, "The Bear S05 Trailer", tvdb_id=366924)["path"])
    library.add(models.ComingSoonTVTrailer(sonarr_series_id=7, tvdb_id=366924, season_number=5, title="The Bear",
                                           status="downloaded", local_path=str(new)))
    library.commit()

    def in_use(paths):
        return retired_files.referenced_paths(library, paths)
    held = retired_files.purge(setting, in_use, reader=lambda s: str(old))
    assert held["held"] == [str(old)] and old.exists(), "kept while Plex's list has it"
    gone = retired_files.purge(setting, in_use, reader=lambda s: str(new))
    assert gone["deleted"] == [str(old)]
    assert not old.exists() and new.read_bytes() == b"NEW VIDEO"
