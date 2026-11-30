"""Trailers for the TV season that is premiering, never an earlier season's.

GitHub issue #53. The TV Sync button took the first of the show's trailers
(TMDB's videos for the show, or IMDB's video page), which for a returning show
is usually an earlier season's, often the first. The Upcoming page's Download
asked TMDB for the season, but then took the top YouTube search result,
whatever season it named, or else the show's trailers.

``find`` serves both. A first season takes the show's trailers, as before. A
later season takes, best first:

1. TMDB's trailers for that season.
2. TMDB's trailers for the show that name that season ("Season 5", "S05",
   "Stranger Things 5"), then ones that name no season and came out after the
   last episode before this season aired (Sonarr's ``previousAiring``).
   TMDB's video types are set by hand, so its names are checked as YouTube
   titles are: no behind-the-scenes videos, recaps or dubs, and cuts made
   after the premiere ("Weeks Ahead Trailer") or red band cuts only after
   the rest (checked against TMDB on November 29, 2026, with 21 shows).
3. A YouTube search result posted by the show's network or the show's own
   channel, whose title is the show's (not a spinoff's) and names the season
   and says trailer or teaser. A "Final Season" trailer, which often carries
   no number, counts when it was posted after the previous season ended.

Otherwise nothing: no trailer is better than an earlier season's, and the next
sync looks again. IMDB's videos carry no names or dates, so they serve first
seasons only.

YouTube's verified badge is not used. A video credited to two channels, which
is how FX and Netflix post their trailers ("FX Networks and The Bear",
"Netflix and Stranger Things"), shows no badge in search results, and
verified channels post reactions and fan-made teasers too (checked against
YouTube on November 29, 2026, with 20 returning shows; see the issue #53
handoff). YouTube sometimes answers a search in a newer layout whose results
yt-dlp reads without channel names; the search is then made once more.
"""

from __future__ import annotations

import asyncio
import datetime
import re
import unicodedata
from typing import Callable, Iterable, List, Optional

TRAILER_TYPES = ("trailer", "teaser")

_UTC = datetime.timezone.utc
_EPOCH = datetime.datetime(1970, 1, 1, tzinfo=_UTC)

# "Doctor Who (2023)", "Ghosts (US)": Sonarr's way of telling shows apart.
_TITLE_SUFFIX = re.compile(r"\s*\([^)]*\)\s*$")
# Apostrophes, straight and curly, join their word: "Grey's" reads "Greys".
_APOSTROPHES = re.compile("['`" + chr(0x2018) + chr(0x2019) + "]")

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20,
}

# On words(): lowercase words, one space apart, with a space at each end.
_SEASON_FORMS = (
    re.compile(r"(?<= )(?:season|series) 0*(\d{1,3})(?= )"),      # Season 5, Series 5 (UK)
    re.compile(r"(?<= )s0*(\d{1,3})(?= )"),                        # S5, S05
    re.compile(r"(?<= )(\d{1,3})(?:st|nd|rd|th) season(?= )"),     # 5th Season
)
_SEASON_WORDS = re.compile(r"(?<= )(?:season|series) (" + "|".join(_NUMBER_WORDS) + r")(?= )")
_TRAILER_WORD = re.compile(r"(?<= )(?:trailer|trailers|teaser|teasers)(?= )")

# Titles that name a show, its season and "trailer" without being one: YouTube's,
# and TMDB's video names, whose types are set by hand ("Season 2 Behind the
# Scenes Trailer" is a Trailer on TMDB's Doctor Who).
_NOT_A_TRAILER = (
    "reaction", "reactions", "react", "reacts", "reacting", "recap", "recaps", "review", "reviews",
    "breakdown", "explained", "explainer", "theory", "theories", "prediction", "predictions",
    "concept", "fanmade", "fan made", "fan film", "fan trailer", "fan edit", "fan cast", "parody",
    "spoof", "honest trailer", "honest trailers", "ai trailer", "ai generated", "made with ai",
    "leak", "leaked", "everything we know", "what we know", "easter eggs", "analysis", "unofficial",
    "fake", "mashup", "behind the scenes", "featurette", "interview", "bloopers", "clip",
    # Home video ("The Collection: Season 2 Trailer" is a Blu-ray of 1960s Doctor Who).
    "collection", "blu ray", "bluray", "dvd", "box set", "boxset", "steelbook",
    # Dubbed or subtitled versions: TV trailers are English.
    "dubbed", "dub", "dublado", "doblado", "subtitulado", "legendado", "latino", "castellano",
    "espanol", "spanish", "deutsch", "german", "francais", "french", "vf", "vostfr", "italiano",
    "italian", "portugues", "portuguese", "hindi", "tamil", "telugu", "malayalam", "kannada",
    "japanese", "korean", "arabic", "turkish", "russian", "polish",
)

# Real trailers that make a worse preroll, so they come after the others: cuts
# made once the season is out, which show episodes already aired ("Weeks Ahead
# Trailer", "Mid Season Critics Trailer", "This Season On"), and red band cuts,
# which YouTube age-restricts, so they often can't be downloaded.
_LATER_CHOICES = (
    "weeks ahead", "mid season", "midseason", "this season on", "now playing", "now streaming",
    "streaming now", "out now", "critics", "next on", "episode", "red band",
)

# Words in a network's name that say nothing about which network it is
# ("Paramount+ with Showtime").
_GENERIC = {
    "tv", "the", "network", "networks", "channel", "plus", "official", "media", "entertainment",
    "studio", "studios", "video", "streaming", "one", "two", "three", "four", "us", "uk", "and",
    "with", "hd", "original", "originals", "now", "go",
}
# A network whose trailers come out under another name.
_NETWORK_ALIASES = {
    "amazon": ("prime",), "prime": ("amazon",), "max": ("hbo",), "hbo": ("max",),
    "fxx": ("fx",), "showtime": ("paramount",), "disney": ("star wars", "marvel"),
}

# What may follow a show's name in its own trailer's title: a season, a trailer
# word or nothing. "Squid Game: The Challenge Season 2" is another show.
_AFTER_SHOW = re.compile(r"(?:season|series|s\d{1,3}|\d{1,2}|official|trailer|trailers|teaser|teasers|final|first|new)")
_YEAR = re.compile(r"(?<= )((?:19|20)\d{2})(?= )")
# YouTube search gives "11 months ago" (about 335 days), then "1 year ago" (365
# days, but anything up to two years): only a time under a year old is known
# to the month.
_KNOWN_TO_THE_MONTH = datetime.timedelta(days=350)
_A_MONTH = datetime.timedelta(days=31)


def show_name(title) -> str:
    """A show's title as trailers name it: "Doctor Who (2023)" -> "Doctor Who"."""
    name = str(title or "").strip()
    return _TITLE_SUFFIX.sub("", name).strip() or name


def words(text) -> str:
    """Text as lowercase words without accents or punctuation, one space
    apart, with a space at each end, so " the bear " tests whole words."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = _APOSTROPHES.sub("", text).replace("&", " and ")
    return " " + " ".join(re.findall(r"[^\W_]+", text)) + " "


def _show_words(show) -> str:
    return words(show_name(show)).strip()


def seasons_named(text, show=None) -> set:
    """The season numbers a video's title names: Season 5, Series 5, S05,
    5th Season, Season Five, and "<show> 5" ("Stranger Things 5")."""
    said = words(text)
    found = {int(n) for form in _SEASON_FORMS for n in form.findall(said)}
    found.update(_NUMBER_WORDS[n] for n in _SEASON_WORDS.findall(said))
    name = _show_words(show) if show else ""
    if name:
        # 1-2 digits only: "The Bear 2022" is a year, not a season.
        found.update(int(n) for n in re.findall(rf"(?<= ){re.escape(name)} 0*(\d{{1,2}})(?= )", said))
    found.discard(0)
    return found


def names_season(text, show, season_number) -> Optional[bool]:
    """True when the title names this season, False when it names only
    others, None when it names none."""
    named = seasons_named(text, show)
    if not named:
        return None
    return int(season_number) in named


def names_show(text, show) -> bool:
    name = _show_words(show)
    return bool(name) and f" {name} " in words(text)


def titled_as_show(text, show) -> bool:
    """The title is this show's own: its name followed by a season, a trailer
    word or nothing ("Squid Game: Season 3 | Official Trailer"), not by
    another show's name ("Squid Game: The Challenge Season 2")."""
    name = _show_words(show).split()
    said = words(text).split()
    if not name:
        return False
    for start in range(len(said) - len(name) + 1):
        if said[start:start + len(name)] == name:
            after = said[start + len(name)] if start + len(name) < len(said) else None
            if after is None or _AFTER_SHOW.fullmatch(after) or after in _NUMBER_WORDS:
                return True
    return False


def names_an_old_year(text, show, today=None) -> bool:
    """A year before last in the title ("Series 2 Launch Trailer (2006)"):
    an old video, whatever season it names. Years in the show's own name
    ("1923") don't count."""
    oldest = (today or datetime.date.today()).year - 1
    own = set(_YEAR.findall(words(show_name(show)))) if show else set()
    return any(int(year) < oldest for year in _YEAR.findall(words(text)) if year not in own)


def _says_any(text, show, phrases) -> bool:
    """The title has one of the phrases, not counting the show's own name."""
    said = words(text)
    own = words(show_name(show)) if show else " "
    return any(f" {p} " in said and f" {p} " not in own for p in phrases)


def not_a_trailer(text, show=None) -> bool:
    """A reaction, recap, behind-the-scenes video, fan-made trailer or dub."""
    return _says_any(text, show, _NOT_A_TRAILER)


def later_choice(text, show=None) -> bool:
    """A cut made once the season was out, or a red band cut."""
    return _says_any(text, show, _LATER_CHOICES)


def is_trailer_title(text, show=None) -> bool:
    """Says trailer or teaser, and isn't a reaction, recap, explainer or
    fan-made one."""
    return bool(_TRAILER_WORD.search(words(text))) and not not_a_trailer(text, show)


def network_names(network) -> List[str]:
    """What a network's trailers are posted under: "Apple TV+" -> apple,
    "Prime Video" -> prime, amazon, "BBC One" -> bbc."""
    parts = words(network).split()
    names = []
    for part in parts:
        part = re.sub(r"(?<=[a-z])\d+$", "", part)  # ITV1 -> itv
        if len(part) > 1 and not part.isdigit() and part not in _GENERIC:
            names.append(part)
    for name in list(names):
        names.extend(_NETWORK_ALIASES.get(name, ()))
    if not names and parts:
        names.append(" ".join(parts))  # "Channel 4", "A&E": the whole name
    return list(dict.fromkeys(names))


def official_channel(channel, network, show) -> bool:
    """Posted by the show's network ("FX Networks and The Bear" for FX) or by
    the show's own channel ("Stranger Things")."""
    posted = words(channel)
    if posted.strip() == "":
        return False
    if any(f" {name} " in posted for name in network_names(network)):
        return True
    name = _show_words(show)
    # Short names ("You") would match too many channels.
    return bool(name) and (" " in name or len(name) >= 5) and f" {name} " in posted


def when(value) -> Optional[datetime.datetime]:
    """An ISO time from TMDB or Sonarr ("2026-05-21T16:00:16.000Z"), or a
    Unix time from YouTube's search, as UTC."""
    if not value:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.datetime.fromtimestamp(value, tz=_UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, datetime.datetime):
        moment = value
    else:
        text = re.sub(r"\.\d+", "", str(value).strip()).replace("Z", "+00:00")
        try:
            moment = datetime.datetime.fromisoformat(text)
        except ValueError:
            try:
                moment = datetime.datetime.fromisoformat(text[:10])
            except ValueError:
                return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_UTC)
    return moment.astimezone(_UTC)


def previous_season_aired(series, season_number) -> Optional[datetime.datetime]:
    """When the last episode before this season aired: the latest
    previousAiring of the show's earlier seasons in Sonarr (specials left
    out). None when Sonarr doesn't say, such as for an unmonitored season."""
    latest = None
    try:
        season_number = int(season_number or 0)
    except (TypeError, ValueError):
        return None
    for season in (series or {}).get("seasons") or []:
        try:
            number = int(season.get("seasonNumber") or 0)
        except (TypeError, ValueError):
            continue
        if 0 < number < season_number:
            aired = when((season.get("statistics") or {}).get("previousAiring"))
            if aired and (latest is None or aired > latest):
                latest = aired
    return latest


def _rank(trailer, show=None) -> tuple:
    """Later choices last (promos cut after the premiere, red band cuts),
    then trailers before teasers, official first, newest first."""
    published = when(trailer.get("published_at")) or _EPOCH
    return (later_choice(trailer.get("name"), show), str(trailer.get("type") or "").lower() != "trailer",
            not trailer.get("official", False), -published.timestamp())


def tmdb_picks(found: Iterable[dict], show, season_number, previous_aired=None) -> List[dict]:
    """TMDB's trailers that belong to this (later) season, best first.

    ``found`` is TVTrailerFetcher.get_season_trailers: the season's own
    videos (season_specific), or else the show's, or IMDB's. Videos whose
    names say they aren't trailers are left out, as they are on YouTube.
    """
    found = [t for t in (found or []) if not not_a_trailer(t.get("name"), show)]
    own = [t for t in found if t.get("season_specific")]
    if own:
        return sorted(own, key=lambda t: _rank(t, show))
    picked = []
    for trailer in found:
        if trailer.get("source") not in ("youtube", "vimeo"):  # IMDB: no names, no dates
            continue
        if str(trailer.get("type") or "").lower() not in TRAILER_TYPES:
            continue
        named = names_season(trailer.get("name"), show, season_number)
        if named:
            picked.append((0, trailer))
        elif named is None and previous_aired is not None:
            published = when(trailer.get("published_at"))
            if published is not None and published > previous_aired:
                picked.append((1, trailer))
    picked.sort(key=lambda item: (item[0],) + _rank(item[1], show))
    return [trailer for _, trailer in picked]


def _posted_after(uploaded, previous_aired, now=None) -> bool:
    """A search result's upload time ("5 months ago", so only known to the
    month) is surely after the previous season ended."""
    now = now or datetime.datetime.now(_UTC)
    return (uploaded is not None and previous_aired is not None
            and uploaded >= now - _KNOWN_TO_THE_MONTH and uploaded - _A_MONTH > previous_aired)


def youtube_picks(results: Iterable[dict], show, season_number, network=None, previous_aired=None,
                  now=None) -> List[dict]:
    """YouTube search results that are this season's trailer from the
    network or the show's channel, as trailer sources, best first.

    A title that names no season counts only as a "Final Season" trailer
    posted after the previous season ended (``previous_aired``), after any
    that name the season.
    """
    now = now or datetime.datetime.now(_UTC)
    picked = []
    for order, result in enumerate(results or []):
        title = result.get("title") or ""
        if not result.get("url") or not titled_as_show(title, show):
            continue
        if not is_trailer_title(title, show) or names_an_old_year(title, show, now.date()):
            continue
        if not official_channel(result.get("channel"), network, show):
            continue
        said = words(title)
        named = names_season(title, show, season_number)
        if named is False:
            continue
        if named is None and not (" final season " in said
                                  and _posted_after(when(result.get("uploaded")), previous_aired, now)):
            continue
        is_trailer = bool(re.search(r"(?<= )trailers?(?= )", said))
        official = " official " in said
        picked.append(((named is None, later_choice(title, show), not official, not is_trailer, order), {
            "source": "youtube",
            "url": result["url"],
            "key": result.get("id"),
            "name": title,
            "channel": result.get("channel"),
            "official": official,
            "type": "trailer" if is_trailer else "teaser",
            "season_specific": True,
        }))
    picked.sort(key=lambda item: item[0])
    return [trailer for _, trailer in picked]


def search_query(show, season_number) -> str:
    return f"{show_name(show)} season {int(season_number)} official trailer"


def none_found_message(season_number) -> str:
    """Why nothing was downloaded, for the Upcoming page's trailer picker."""
    try:
        season_number = int(season_number or 1)
    except (TypeError, ValueError):
        season_number = 1
    if season_number <= 1:
        return "No trailer found for this show"
    return (f"No trailer for season {season_number} is out yet, or none could be found. NeX-Up only "
            f"downloads a returning show's trailer for its new season, never one from an earlier season.")


async def find(fetcher, title, season_number, *, network=None, tvdb_id=None, imdb_id=None,
               previous_aired=None, search: Optional[Callable] = None,
               log: Optional[Callable[[str], None]] = None) -> List[dict]:
    """Trailer sources for this show's ``season_number``, best first; empty
    when a later season has no trailer of its own yet.

    ``fetcher`` is a TVTrailerFetcher. ``search`` stands in for
    radarr_connector.search_youtube_trailers(query, limit).
    """
    say = log or (lambda message: None)
    try:
        season = int(season_number or 1)
    except (TypeError, ValueError):
        season = 1
    label = f"'{title}' S{season}"
    found = []
    if tvdb_id or imdb_id:
        found = await fetcher.get_season_trailers(tvdb_id=tvdb_id, imdb_id=imdb_id, season_number=max(season, 1))
    if season <= 1:
        # A new show: its trailers are the season's. Sorted as the show's
        # trailers always were (yt-dlp friendly sources, trailers, official).
        return sorted(found or [], key=lambda t: (t.get("source") == "imdb", str(t.get("type") or "").lower() != "trailer",
                                                  not t.get("official", False), -(t.get("size") or 1080)))

    picks = tmdb_picks(found, title, season, previous_aired)
    if picks:
        which = "TMDB's trailer for that season" if picks[0].get("season_specific") else "a TMDB show trailer for that season"
        say(f"{label}: using {which} ({picks[0].get('name') or picks[0].get('url')})")
        return picks
    season_videos = [t for t in found if t.get("season_specific")]
    if season_videos:
        names = "; ".join(str(t.get("name") or t.get("url")) for t in season_videos[:2])
        say(f"{label}: TMDB's videos for season {season} aren't trailers ({names})")
    elif found:
        say(f"{label}: TMDB and IMDB have no trailer for season {season}; their show trailers are for earlier seasons or can't be dated")

    if search is None:
        from backend.radarr_connector import search_youtube_trailers as search
    query = search_query(title, season)
    loop = asyncio.get_running_loop()
    try:
        results = await loop.run_in_executor(None, search, query, 10)
        if results and not any(r.get("channel") for r in results):
            # YouTube's newer search layout, read without channel names: who
            # posted what can't be told, so ask once more (it usually answers
            # in the other layout).
            say(f"{label}: YouTube's search results came without channel names; searching again")
            results = await loop.run_in_executor(None, search, query, 10) or results
    except Exception as exc:
        say(f"{label}: YouTube search failed: {exc}")
        return []
    picks = youtube_picks(results, title, season, network, previous_aired)
    if picks:
        say(f"{label}: using YouTube '{picks[0]['name']}' from {picks[0].get('channel') or 'the network'}")
    else:
        say(f"{label}: no season {season} trailer from {network or 'the network'} or the show's channel on YouTube yet")
    return picks
