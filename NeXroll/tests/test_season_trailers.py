"""A returning show gets its new season's trailer or none (issue #53).

The TV Sync button took the show's first trailer, which for a returning show
is usually an earlier season's. The Upcoming page's Download took the top
YouTube result whatever season it named, or else the show's trailers.
backend/season_trailers.py decides for both now.

The YouTube results below are real: flat searches made on November 29, 2026
("The Bear season 5 official trailer" and so on), trimmed to title and
channel. FX's and Netflix's own uploads are credited to two channels and
carry no verified badge there, which is why the channel's name is checked
and the badge is not.
"""

import asyncio
import datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from backend import models, season_trailers
from tests import test_sonarr_servers as S
from tests.test_nexup_option_fixes import db, load_main  # noqa: F401 (db is a fixture)

UTC = datetime.timezone.utc
NOW = datetime.datetime.now(UTC)


def ago(days):
    return (NOW - datetime.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def months_ago(months):
    """A search result's upload time as YouTube's "N months ago" gives it."""
    return int((NOW - datetime.timedelta(days=round(30.4 * months))).timestamp())


def result(title, channel, vid="x", uploaded=None):
    return {"id": vid, "title": title, "channel": channel, "url": f"https://www.youtube.com/watch?v={vid}",
            "uploaded": uploaded}


BEAR_SEARCH = [  # "The Bear season 5 official trailer"
    result("The Bear | Season 5 Official Trailer | Jeremy Allen White, Ayo Edebiri, Ebon Moss-Bachrach | FX",
           "FX Networks and The Bear", "bear5"),
    result("FX's The Bear Season 5 | Official Trailer | Disney+ UK", "Disney Plus UK", "bear5uk"),
    result("The Bear | S5 Teaser - The Kitchen Is Calling Again | FX", "FX Networks and The Bear", "bear5teaser"),
    result("El Oso | Tráiler Subtitulado | Disney+", "Hulu Latinoamérica", "eloso"),
    result("The Bear Season 5 Trailer Breakdown: The End Is Finally Here!", "Beyond the Mesa", "breakdown"),
    result("THE BEAR Season 5 Ending Explained", "BrainPilot", "explained"),
    result("The Bear | Season 5 Official Trailer | REACTION", "Married2theReal", "reaction"),
    result("The Bear | Season 4 Official Trailer | Jeremy Allen White, Ayo Edebiri, Ebon Moss-Bachrach | FX",
           "FX Networks", "bear4"),
    result("THE BEAR Season 5 Official Trailer (2026) Jeremy Allen White, Ayo Edebiri", "KinoCheck.com", "kino"),
    result("The Bear Season 5 Trailer", "Rotten Tomatoes TV", "rt"),
]

SEVERANCE_SEARCH = [  # "Severance season 3 official trailer": no trailer from Apple yet
    result("Severance — Season 3 Renewal | Apple TV", "Apple TV", "renewal"),
    result("Severance | Season 3 | Teaser Trailer", "The FIlmatic", "filmatic"),
    result("Severance Season 3 | Trailer | Apple TV +", "Screen Explain TV", "screenexplain"),
    result("Tim Cook - Severance trailer", "Macieira TV", "cook"),
    result("Severance Season 3 (2026) | OFFICIAL TRAILER — The System Fights Back | Apple TV+",
           "PrimeFlix TV", "primeflix"),
    result("SEVERANCE Season 3 Teaser (2026)", "ONE Media", "onemedia"),  # a verified channel
    result("Honest Trailers | Severance", "Screen Junkies", "honest"),
]

STRANGER_SEARCH = [  # "Stranger Things 5 official trailer"
    result("Stranger Things 5 | Official Trailer | Netflix", "Netflix and Stranger Things", "st5"),
    result("Stranger Things 5 | Official Teaser | Netflix", "Netflix", "st5teaser"),
    result("Stranger Things 5 | Volume 2 Trailer | Netflix", "Netflix", "st5v2"),
    result("Stranger Things 5 | Hindi Finale Trailer | Netflix India", "Netflix India", "st5hindi"),
    result("Stranger Things 5 | Volume 1 Trailer | Netflix", "Stranger Things", "st5v1"),
    result("Stranger Things 5 | Date Announcement | Netflix", "Netflix", "st5date"),
    result("Stranger Things 5 | First Five Minutes | Netflix", "Netflix", "st5minutes"),
]


DOCTOR_WHO_SEARCH = [  # "Doctor Who season 2 official trailer": three eras share season numbers
    result("Doctor Who | Season 2 Official Trailer | Disney+", "Disney Plus", "disney"),
    result("Season 2 TRAILER | Doctor Who", "Doctor Who", "dw2025"),  # posted 2025
    result("The Collection: Season 2 Trailer | Doctor Who", "Doctor Who", "collection"),  # 1960s Blu-ray
    # The channel posted the 2006 trailer seven months ago: only the year gives it away.
    result("Think You've Seen It All? | Series 2 Launch Trailer (2006) | Doctor Who", "Doctor Who", "dw2006"),
    result("The Storyteller | The Collection: Season 2 Announcement Trailer | Doctor Who", "Doctor Who", "storyteller"),
    result("Doctor Who Returns in 2025... | Season 2 TEASER | Doctor Who", "Doctor Who", "returns"),
]

BOYS_SEARCH = [  # "The Boys season 5 official trailer": Prime Video billed it as the final season
    result("The Boys Season 5 | Official Final Trailer", "Sony Pictures Television", "sony", months_ago(8)),
    result("THE BOYS Season 5 Official Trailer (2026)", "KinoCheck.com", "kino", months_ago(11)),
    result("The Boys - Final Season Teaser Trailer | Prime Video", "Prime Video", "finalteaser", months_ago(11)),
    result("The Boys – Final Season Trailer | Prime Video", "Prime Video", "finaltrailer", months_ago(8)),
    result("The Boys: Season 5 (2026) | New Trailer | Prime Video", "TeaserCon", "teasercon", months_ago(11)),
    result("The Boys Season 5 CCXP Teaser | 'The Final Season'", "Rotten Tomatoes TV", "ccxp", months_ago(11)),
]


def keys(picks):
    return [p["key"] for p in picks]


# ---- Which season a title names --------------------------------------------

def test_the_ways_a_title_names_a_season():
    named = season_trailers.seasons_named
    assert named("The Bear | Season 5 Official Trailer | FX", "The Bear") == {5}
    assert named("The Bear | S05 Teaser", "The Bear") == {5}
    assert named("THE BEAR S5 Teaser - The Kitchen Is Calling Again", "The Bear") == {5}
    assert named("Doctor Who: Series 2 Trailer", "Doctor Who (2023)") == {2}
    assert named("The Bear 5th Season Trailer", "The Bear") == {5}
    assert named("Ted Lasso — Season Three Official Trailer", "Ted Lasso") == {3}
    assert named("Stranger Things 5 | Official Trailer | Netflix", "Stranger Things") == {5}
    assert named("Stranger Things 4 | Volume 2 Trailer", "Stranger Things") == {4}, "a volume is not a season"
    assert named("The Bear 2022 Official Trailer", "The Bear") == set(), "a year is not a season"
    assert named("The Bear Official Trailer", "The Bear") == set()
    assert named("PS5 Gameplay Trailer", "The Bear") == set()


def test_titles_are_compared_without_punctuation_accents_or_apostrophes():
    curly = chr(0x2019)
    assert season_trailers.words(f"Grey{curly}s Anatomy | Season 22") == " greys anatomy season 22 "
    assert season_trailers.seasons_named(f"Grey{curly}s Anatomy Season 22 Official Trailer", "Grey's Anatomy") == {22}
    assert season_trailers.words("Sh" + chr(0x014D) + "gun & Co.") == " shogun and co "
    assert season_trailers.titled_as_show("Shogun Season 2 | Official Trailer | FX", "Sh" + chr(0x014D) + "gun")


def test_names_season_tells_this_season_from_others():
    assert season_trailers.names_season("The Bear Season 5 Trailer", "The Bear", 5) is True
    assert season_trailers.names_season("The Bear Season 4 Trailer", "The Bear", 5) is False
    assert season_trailers.names_season("The Bear Season 50 Trailer", "The Bear", 5) is False
    assert season_trailers.names_season("The Bear Official Trailer", "The Bear", 5) is None


def test_reactions_explainers_and_fan_trailers_are_not_trailers():
    is_trailer = season_trailers.is_trailer_title
    assert is_trailer("The Bear | Season 5 Official Trailer | FX", "The Bear")
    assert is_trailer("The Bear | S5 Teaser | FX", "The Bear")
    assert not is_trailer("The Bear | Season 5 Official Trailer | REACTION", "The Bear")
    assert not is_trailer("The Bear Season 5 Trailer Breakdown", "The Bear")
    assert not is_trailer("The Bear Season 5 Concept Trailer", "The Bear")
    assert not is_trailer("The Bear Season 5 Fan Made Trailer", "The Bear")
    assert not is_trailer("THE BEAR Season 5 Ending Explained", "The Bear"), "no trailer at all"
    assert not is_trailer("Stranger Things 5 | Hindi Finale Trailer", "Stranger Things"), "TV trailers are English"
    assert is_trailer("Review Season 3 Official Trailer", "Review"), "the show's own name is not a reaction word"


def test_which_channels_are_the_network_or_the_show():
    official = season_trailers.official_channel
    assert official("FX Networks and The Bear", "FX", "The Bear")
    assert official("FX Networks", "FX", "The Bear")
    assert official("Netflix and Stranger Things", "Netflix", "Stranger Things")
    assert official("Stranger Things", "Netflix", "Stranger Things"), "the show's own channel"
    assert official("Apple TV", "Apple TV+", "Severance")
    assert official("Prime Video", "Amazon", "Reacher")
    assert official("HBO Max", "Max", "The Pitt")
    assert official("Channel 4", "Channel 4", "Derry Girls")
    assert not official("Married2theReal", "FX", "The Bear")
    assert not official("Disney Plus UK", "FX", "The Bear")
    assert not official("Screen Explain TV", "Apple TV+", "Severance")
    assert not official("Thank You Studios", "Netflix", "You"), "too short a name to find in a channel's"
    assert not official("", "FX", "The Bear")
    assert official("Star Wars", "Disney+", "Andor") and official("Marvel Entertainment", "Disney+", "Daredevil")
    assert season_trailers.network_names("Paramount+ with Showtime") == ["paramount", "showtime"]
    assert not official("Fun With Movies", "Paramount+ with Showtime", "Dexter: Resurrection")


def test_a_spinoff_is_not_the_show():
    titled = season_trailers.titled_as_show
    assert titled("Squid Game: Season 2 | Official Teaser | Netflix", "Squid Game")
    assert not titled("Squid Game: The Challenge Season 2 | Official Trailer | Netflix", "Squid Game")
    assert not titled("Stranger Things: Tales From '85 | Official Trailer | Netflix", "Stranger Things")
    assert not titled("Dexter: Resurrection | Season 2 Official Trailer", "Dexter")
    assert titled("Dexter: Resurrection | Season 2 Official Trailer", "Dexter: Resurrection")
    assert not titled("The Last Of Us Part III - Official Trailer | Naughty Dog", "The Last of Us")
    assert titled("Doctor Who Returns in 2025... | Season 2 TEASER | Doctor Who", "Doctor Who (2023)")
    squid = [result("Squid Game: The Challenge Season 2 | Official Trailer | Netflix", "Netflix", "challenge"),
             result("Squid Game: Season 2 | Official Teaser | Netflix", "Netflix", "teaser")]
    assert keys(season_trailers.youtube_picks(squid, "Squid Game", 2, "Netflix")) == ["teaser"]


def test_an_old_year_in_the_title_is_an_old_video():
    old = season_trailers.names_an_old_year
    today = datetime.date(2026, 11, 29)
    assert old("Think You've Seen It All? | Series 2 Launch Trailer (2006) | Doctor Who", "Doctor Who", today)
    assert not old("THE BOYS Season 5 Official Trailer (2026)", "The Boys", today)
    assert not old("Fallout: Season 2 - Official Trailer (2025)", "Fallout", today), "last year is fine"
    assert not old("1923 Season 2 | Official Trailer", "1923", today), "the show's own name"


def test_doctor_who_gets_its_own_eras_season_2():
    searched = datetime.datetime(2026, 11, 29, tzinfo=UTC)  # "Returns in 2025" was last year then
    picks = season_trailers.youtube_picks(DOCTOR_WHO_SEARCH, "Doctor Who (2023)", 2, "BBC One", now=searched)
    assert keys(picks) == ["dw2025", "returns"]


def test_a_final_season_trailer_counts_once_the_last_season_has_ended():
    s4_finale = NOW - datetime.timedelta(days=500)
    picks = season_trailers.youtube_picks(BOYS_SEARCH, "The Boys", 5, "Prime Video", s4_finale)
    assert keys(picks) == ["finalteaser", "finaltrailer"]
    # No number, so it needs a date it can trust.
    assert season_trailers.youtube_picks(BOYS_SEARCH, "The Boys", 5, "Prime Video", None) == []
    recently_ended = NOW - datetime.timedelta(days=200)
    assert season_trailers.youtube_picks(BOYS_SEARCH, "The Boys", 5, "Prime Video", recently_ended) == []
    a_year_ago = [dict(r, uploaded=int((NOW - datetime.timedelta(days=365)).timestamp())) for r in BOYS_SEARCH]
    assert season_trailers.youtube_picks(a_year_ago, "The Boys", 5, "Prime Video", s4_finale) == [], \
        "'1 year ago' can mean almost two"


# ---- YouTube ------------------------------------------------------------------

def test_the_networks_own_trailer_for_the_season_is_picked():
    picks = season_trailers.youtube_picks(BEAR_SEARCH, "The Bear", 5, "FX")
    assert keys(picks) == ["bear5", "bear5teaser"]
    assert picks[0]["type"] == "trailer" and picks[0]["season_specific"] is True


def test_a_search_with_no_trailer_for_the_season_picks_nothing():
    # Before, the top result was downloaded whatever it was.
    assert season_trailers.youtube_picks(BEAR_SEARCH, "The Bear", 6, "FX") == []
    assert season_trailers.youtube_picks(SEVERANCE_SEARCH, "Severance", 3, "Apple TV+") == []


def test_the_last_seasons_trailer_is_found_for_the_last_season():
    assert keys(season_trailers.youtube_picks(BEAR_SEARCH, "The Bear", 4, "FX")) == ["bear4"]


def test_a_show_number_title_counts_and_official_comes_first():
    picks = season_trailers.youtube_picks(STRANGER_SEARCH, "Stranger Things", 5, "Netflix")
    assert keys(picks) == ["st5", "st5teaser", "st5v2", "st5v1"]


# ---- TMDB -----------------------------------------------------------------------

def video(name, published, kind="trailer", official=True, source="youtube", key=None, **extra):
    return dict(source=source, url=f"https://www.youtube.com/watch?v={key or name}", key=key or name, name=name,
                type=kind, official=official, size=1080, published_at=published, **extra)


def test_tmdbs_trailer_for_the_season_comes_first():
    found = [video("S5: Official Trailer", ago(10), key="s5", season_specific=True),
             video("S5: Teaser", ago(60), kind="teaser", key="s5t", season_specific=True)]
    assert keys(season_trailers.tmdb_picks(found, "The Bear", 5)) == ["s5", "s5t"]


def test_show_trailers_count_only_when_they_are_this_seasons():
    finale = NOW - datetime.timedelta(days=200)
    found = [video("Official Trailer", ago(1500), key="s1"),
             video("Season 2 Official Trailer", ago(1100), key="s2"),
             video("Season 4 Official Trailer", ago(400), key="s4"),
             video("Official Teaser", ago(30), kind="teaser", key="new"),
             video("Season 5 Date Announcement", ago(90), kind="teaser", key="s5date"),
             video("Opening Credits", ago(20), kind="opening credits", key="credits")]
    for t in found:
        t["season_specific"] = False
    picks = season_trailers.tmdb_picks(found, "The Bear", 5, finale)
    assert keys(picks) == ["s5date", "new"], "named for season 5, then undated-by-name but after season 4 ended"
    # Without the date of the last season's finale, an unnamed trailer can't be placed.
    assert keys(season_trailers.tmdb_picks(found, "The Bear", 5, None)) == ["s5date"]


def test_imdb_videos_are_never_used_for_a_later_season():
    imdb = [{"source": "imdb", "url": "https://www.imdb.com/video/vi1/", "key": "vi1", "name": "IMDB Trailer",
             "type": "trailer", "official": True, "season_specific": False}]
    assert season_trailers.tmdb_picks(imdb, "The Bear", 5, NOW - datetime.timedelta(days=900)) == []


# TMDB's own season videos as TVTrailerFetcher names them ("S2: ..."), from TMDB
# on November 29, 2026. Their types are set by hand.

def season_video(name, published, kind="trailer", key=None):
    return video(name, published, kind=kind, key=key, season_specific=True)


def test_tmdb_videos_whose_names_say_they_arent_trailers_are_left_out():
    doctor_who = [season_video("S2: Season 2 Behind the Scenes Trailer", "2025-04-03T10:00:00.000Z", key="bts"),
                  season_video("S2: Season 2 Official Trailer #2", "2025-03-24T17:00:00.000Z", key="t2"),
                  season_video("S2: Season 2 Trailer", "2025-03-02T12:00:00.000Z", key="t1"),
                  season_video("S2: Season 2 Teaser", "2024-12-25T19:00:00.000Z", kind="teaser", key="teaser")]
    assert keys(season_trailers.tmdb_picks(doctor_who, "Doctor Who (2023)", 2)) == ["t2", "t1", "teaser"], \
        "the newest Trailer on TMDB was a behind-the-scenes video"
    # The show's videos too.
    show = [video("Season 5 Recap", ago(20), key="recap", season_specific=False),
            video("Season 5 Official Trailer", ago(30), key="s5", season_specific=False)]
    assert keys(season_trailers.tmdb_picks(show, "The Bear", 5)) == ["s5"]


def test_cuts_made_after_the_premiere_and_red_band_cuts_come_last():
    peacemaker = [  # premiered August 21, 2025
        season_video("S2: S2 - Mid Season Critics Trailer", "2025-09-20T16:00:00.000Z", key="critics"),
        season_video("S2: Season 2: Weeks Ahead Trailer", "2025-08-28T16:00:00.000Z", key="ahead"),
        season_video("S2: S2 Official Red Band Trailer", "2025-08-14T16:00:00.000Z", key="redband"),
        season_video("S2: Season 2 Official Trailer", "2025-07-26T16:00:00.000Z", key="official")]
    assert keys(season_trailers.tmdb_picks(peacemaker, "Peacemaker", 2)) == ["official", "critics", "ahead", "redband"]
    fallout = [  # premiered December 17, 2025
        season_video("S2: Season Two - This Season On", "2025-12-20T17:00:00.000Z", key="on"),
        season_video("S2: Season Two Official Trailer", "2025-11-13T17:00:00.000Z", key="official"),
        season_video("S2: Season 2 Teaser Trailer", "2025-08-19T17:00:00.000Z", key="teaser")]
    assert keys(season_trailers.tmdb_picks(fallout, "Fallout", 2)) == ["official", "teaser", "on"]
    dragon = [
        season_video("S3: S3 Weeks Ahead Trailer", "2026-06-22T16:00:00.000Z", key="ahead"),
        season_video("S3: Season 3 Official Final Trailer", "2026-05-29T16:00:00.000Z", key="final"),
        season_video("S3: Season 3 Official Teaser Trailer", "2026-04-27T16:00:00.000Z", key="teaser")]
    assert keys(season_trailers.tmdb_picks(dragon, "House of the Dragon", 3))[0] == "final"
    squid = [
        season_video("S2: Season 2 - Now Playing [ENG SUB]", "2024-12-26T08:00:00.000Z", kind="teaser", key="now"),
        season_video("S2: Season 2 Official Teaser [Subtitled]", "2024-10-31T08:00:00.000Z", kind="teaser", key="teaser")]
    assert keys(season_trailers.tmdb_picks(squid, "Squid Game", 2)) == ["teaser", "now"]


def test_a_later_choice_word_in_the_shows_own_name_doesnt_count():
    found = [season_video("S2: Season 2 Official Trailer", "2026-01-10T16:00:00.000Z", key="older"),
             season_video("S2: Critics Season 2 Official Trailer", "2026-02-10T16:00:00.000Z", key="newer")]
    assert keys(season_trailers.tmdb_picks(found, "Critics", 2)) == ["newer", "older"]


def test_a_youtube_cut_made_after_the_premiere_comes_after_the_trailer():
    results = [result("House of the Dragon Season 3 | Official Weeks Ahead Trailer | HBO Max", "HBO Max", "ahead"),
               result("House of the Dragon Season 3 | Official Final Trailer | HBO Max", "HBO Max", "final")]
    assert keys(season_trailers.youtube_picks(results, "House of the Dragon", 3, "HBO")) == ["final", "ahead"]


def test_the_previous_seasons_last_episode_dates_unnamed_trailers():
    series = {"seasons": [
        {"seasonNumber": 0, "statistics": {"previousAiring": "2026-01-01T02:00:00Z"}},  # a special
        {"seasonNumber": 3, "statistics": {"previousAiring": "2024-07-10T01:00:00Z"}},
        {"seasonNumber": 4, "statistics": {"previousAiring": "2025-06-26T01:00:00Z"}},
        {"seasonNumber": 5, "statistics": {}},
        {"seasonNumber": 2, "statistics": {"previousAiring": None}},
    ]}
    assert season_trailers.previous_season_aired(series, 5) == datetime.datetime(2025, 6, 26, 1, tzinfo=UTC)
    assert season_trailers.previous_season_aired(series, 4) == datetime.datetime(2024, 7, 10, 1, tzinfo=UTC)
    assert season_trailers.previous_season_aired({"seasons": [{"seasonNumber": 4, "statistics": {}}]}, 5) is None
    assert season_trailers.previous_season_aired(None, 5) is None


# ---- find(): what both download paths call ---------------------------------------

class Fetcher:
    """TVTrailerFetcher with TMDB's answers given per show and season."""
    season = {}  # (tvdb, season) -> videos
    show = {}    # tvdb -> videos
    imdb = {}    # tvdb -> videos

    def __init__(self, *args, **kwargs):
        pass

    async def get_season_trailers(self, tmdb_id=None, season_number=1, tvdb_id=None, imdb_id=None):
        own = [dict(v, season_specific=True) for v in Fetcher.season.get((tvdb_id, season_number), [])]
        rest = Fetcher.show.get(tvdb_id) or Fetcher.imdb.get(tvdb_id) or []
        return own or [dict(v, season_specific=False) for v in rest]

    async def get_tv_trailers(self, tmdb_id=None, tvdb_id=None, imdb_id=None):
        return [dict(v) for v in Fetcher.show.get(tvdb_id) or Fetcher.imdb.get(tvdb_id) or []]


@pytest.fixture(autouse=True)
def _fresh_fetcher():
    Fetcher.season, Fetcher.show, Fetcher.imdb = {}, {}, {}
    yield


def find(season, search=(), fails=False, **kwargs):
    queries = []

    def fake_search(query, limit):
        queries.append(query)
        if fails:
            raise RuntimeError("HTTP Error 429")
        return list(search)
    kwargs.setdefault("network", "FX")
    kwargs.setdefault("tvdb_id", 1)
    found = asyncio.run(season_trailers.find(Fetcher(), kwargs.pop("title", "The Bear"), season,
                                             search=fake_search, **kwargs))
    return keys(found), queries


def test_a_first_season_takes_the_shows_trailers_as_before():
    Fetcher.imdb[1] = [{"source": "imdb", "url": "https://www.imdb.com/video/vi9/", "key": "vi9", "type": "trailer"}]
    assert find(1) == (["vi9"], []), "new shows still use IMDB without a TMDB key, and no YouTube search"


def test_a_later_season_never_takes_an_earlier_seasons_trailer():
    # The issue's case: TMDB only has the show's older trailers.
    Fetcher.show[1] = [video("Official Trailer", ago(1500), key="s1"), video("Season 4 Trailer", ago(400), key="s4")]
    assert find(5, BEAR_SEARCH[7:8]) == ([], ["The Bear season 5 official trailer"])


def test_a_later_season_takes_tmdbs_season_trailer_without_searching():
    Fetcher.season[(1, 5)] = [video("Official Trailer", ago(5), key="s5")]
    assert find(5, BEAR_SEARCH) == (["s5"], [])


def test_a_later_season_falls_back_to_the_networks_upload():
    Fetcher.show[1] = [video("Official Trailer", ago(1500), key="s1")]
    picks, queries = find(5, BEAR_SEARCH, previous_aired=NOW - datetime.timedelta(days=300))
    assert picks == ["bear5", "bear5teaser"]
    assert queries == ["The Bear season 5 official trailer"]


def test_youtube_is_searched_when_tmdbs_season_videos_arent_trailers():
    Fetcher.season[(1, 5)] = [video("Season 5 Behind the Scenes Trailer", ago(5), key="bts")]
    said = []
    picks, queries = find(5, BEAR_SEARCH, log=said.append)
    assert picks == ["bear5", "bear5teaser"]
    assert queries == ["The Bear season 5 official trailer"]
    assert any("aren't trailers (Season 5 Behind the Scenes Trailer)" in line for line in said)


def test_a_show_without_ids_or_a_tmdb_key_still_gets_the_networks_upload():
    picks, _ = find(5, BEAR_SEARCH, tvdb_id=None)
    assert picks == ["bear5", "bear5teaser"]
    Fetcher.imdb[1] = [{"source": "imdb", "url": "https://www.imdb.com/video/vi9/", "key": "vi9", "type": "trailer"}]
    assert find(5, BEAR_SEARCH)[0] == ["bear5", "bear5teaser"], "IMDB's page is skipped for a later season"


def test_a_failed_search_downloads_nothing():
    assert find(5, BEAR_SEARCH, fails=True)[0] == []


def test_results_without_channel_names_are_searched_again():
    """YouTube's newer search layout comes back from yt-dlp without channel
    names (seen live for Severance and Fallout); who posted what can't be told."""
    nameless = [dict(r, channel=None) for r in BEAR_SEARCH]
    answers = [nameless, BEAR_SEARCH]
    queries = []

    def search(query, limit):
        queries.append(query)
        return answers[len(queries) - 1]
    picks = asyncio.run(season_trailers.find(Fetcher(), "The Bear", 5, network="FX", search=search))
    assert keys(picks) == ["bear5", "bear5teaser"] and len(queries) == 2
    answers[1] = nameless
    queries.clear()
    assert asyncio.run(season_trailers.find(Fetcher(), "The Bear", 5, network="FX", search=search)) == []
    assert len(queries) == 2, "only once more"


def test_the_search_leaves_out_sonarrs_year_suffix():
    assert find(2, [], title="Doctor Who (2023)", network="BBC One")[1] == ["Doctor Who season 2 official trailer"]


# ---- The two download paths, end to end --------------------------------------------

def returning_show(network="FX", season=5, finale_days_ago=300):
    """The Bear on the fake Sonarr: seasons 1-4 downloaded, season 5 premieres in 10 days."""
    seasons = {n: (8, 8) for n in range(1, season)}
    seasons[season] = (0, 10)
    show = S.series(7, 366924, "The Bear", seasons)
    show["network"] = network
    for entry in show["seasons"]:
        number = entry["seasonNumber"]
        if number < season:
            aired = NOW - datetime.timedelta(days=finale_days_ago + (season - 1 - number) * 365)
            entry["statistics"]["previousAiring"] = aired.strftime("%Y-%m-%dT%H:%M:%SZ")
    premiere = S.premiere(7, 366924, "The Bear", season, 10)
    premiere["series"]["network"] = network
    S.SERVERS[S.HD] = {"series": [show], "calendar": [premiere]}


class Downloads:
    """TrailerDownloader that records the URL it was asked for."""
    urls = []

    def __init__(self, storage_path, quality="1080", **options):
        self.base = Path(storage_path)

    async def download_trailer(self, url, title, tmdb_id=None, tvdb_id=None, year=None, **kwargs):
        Downloads.urls.append(url)
        path = self.base / "tv" / f"{title.replace(' ', '_')}_tvdb{tvdb_id}_trailer.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * 1024)
        return {"path": str(path), "size_mb": 0.001, "duration": 100, "resolution": "1080p"}

    def get_storage_usage(self):
        return {"total_size_gb": 0, "total_size_mb": 0}

    def cleanup_partial_downloads(self, *args, **kwargs):
        return 0


def run(db, name, search, **kwargs):
    Downloads.urls = []
    env = load_main(db, {name})
    with patch("backend.sonarr_connector.TVTrailerFetcher", Fetcher), \
            patch("backend.radarr_connector.TrailerDownloader", Downloads), \
            patch("backend.radarr_connector.search_youtube_trailers", lambda query, limit=3, search_pool=10: list(search)):
        return asyncio.run(env[name](db=db, **kwargs))


def test_tv_sync_skips_a_returning_show_with_only_old_trailers(db):
    returning_show()
    Fetcher.show[366924] = [video("Official Trailer", ago(1500), key="s1"),
                            video("Season 4 Official Trailer", ago(400), key="s4")]
    result = run(db, "sync_sonarr_trailers", BEAR_SEARCH[7:])  # last season's trailer, and others' uploads
    assert Downloads.urls == [], "it used to download the show's first trailer"
    assert result["downloaded"] == 0
    assert result["skipped_no_trailer"] == 1 and result["skipped_no_season_trailer"] == 1
    assert "no trailer for the new season yet" in result["help"]
    assert db.query(models.ComingSoonTVTrailer).count() == 0, "nothing blocks the next sync from trying again"


def test_tv_sync_downloads_the_new_seasons_trailer(db):
    returning_show()
    Fetcher.show[366924] = [video("Official Trailer", ago(1500), key="s1")]
    result = run(db, "sync_sonarr_trailers", BEAR_SEARCH)
    assert result["downloaded"] == 1
    assert Downloads.urls == ["https://www.youtube.com/watch?v=bear5"]
    row = db.query(models.ComingSoonTVTrailer).one()
    assert (row.season_number, row.trailer_url) == (5, "https://www.youtube.com/watch?v=bear5")


def test_tv_sync_uses_a_tmdb_trailer_from_after_the_last_season(db):
    returning_show(finale_days_ago=300)
    Fetcher.show[366924] = [video("Official Trailer", ago(1500), key="s1"), video("Teaser", ago(20), "teaser", key="new")]
    run(db, "sync_sonarr_trailers", [])
    assert Downloads.urls == ["https://www.youtube.com/watch?v=new"]


def test_upcoming_download_asks_for_the_picker_instead_of_an_old_trailer(db):
    returning_show()
    Fetcher.show[366924] = [video("Official Trailer", ago(1500), key="s1")]
    with pytest.raises(HTTPException) as failed:
        run(db, "download_tv_trailer", BEAR_SEARCH[7:], sonarr_series_id=7, season_number=5, trailer_url=None)
    assert failed.value.status_code == 404
    assert "season 5" in failed.value.detail and "earlier season" in failed.value.detail
    assert Downloads.urls == [], "it used to take the top search result, or the show's trailer"


def test_upcoming_download_gets_the_new_seasons_trailer(db):
    returning_show()
    answer = run(db, "download_tv_trailer", BEAR_SEARCH, sonarr_series_id=7, season_number=5, trailer_url=None)
    assert answer["success"] is True
    assert Downloads.urls == ["https://www.youtube.com/watch?v=bear5"]


def test_a_trailer_picked_by_hand_is_downloaded_as_is(db):
    returning_show()
    picked = "https://www.youtube.com/watch?v=chosen"
    answer = run(db, "download_tv_trailer", [], sonarr_series_id=7, season_number=5, trailer_url=picked)
    assert answer["success"] is True and Downloads.urls == [picked]
