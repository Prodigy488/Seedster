"""Poster pictures for movies and TV shows.

Only the cleaned-up title (and year) of a movie, or the name of a show, is sent: movies go to Wikipedia's search,
shows to TVmaze. No account or key is needed and nothing else about you or your files is sent. Pictures are saved in
Seedster's own folder so each is fetched once, and the whole thing can be turned off in Settings."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request

UA = "Seedster/0.22 (desktop torrent client; one-off poster lookups; https://github.com/)"
_QUALITY = re.compile(
    r"\b(2160p|1080p|1080i|720p|480p|4k|uhd|bluray|blu-ray|bdrip|brrip|webrip|web-dl|webdl|hdrip|hdtv|dvdrip|dvdscr|remux|"
    r"x264|x265|h264|h265|hevc|xvid|divx|aac|ac3|dts|hdr|10bit|extended|unrated|remastered|proper|repack|multi|"
    r"imax|directors?[ .]cut)\b", re.I)
_YEAR = re.compile(r"[\s(\[.]((?:19|20)\d{2})(?=[\s)\].]|$)")
_SXXEYY = re.compile(r"\bs(\d{1,2})[ ._-]?e(\d{1,3})\b|\b(\d{1,2})x(\d{2,3})\b", re.I)
_SEASON_DIR = re.compile(r"^(season|series|s)[ ._-]?\d+$|^specials?$", re.I)


def _tidy(s: str) -> str:
    s = re.sub(r"\[[^\]]*\]", " ", s)                       # [group] [1080p]
    s = re.sub(r"[._]+", " ", s)
    s = re.sub(r"\s+-\s*[A-Za-z0-9]+$", "", s)              # trailing -RELEASEGROUP
    return re.sub(r"\s+", " ", s).strip(" -")


def clean_movie(stem: str) -> tuple[str, int]:
    """'Dune.2021.1080p.BluRay.x264-GRP' -> ('Dune', 2021)."""
    s = re.sub(r"\[[^\]]*\]", " ", stem).replace("_", " ")
    s = re.sub(r"(?<=\w)\.(?=\w)", " ", s)
    year = 0
    ys = [m for m in _YEAR.finditer(" " + s)]
    ys = [m for m in ys if m.start() > 1]                    # a title that is itself a year ("1917", "2012") stays
    if ys:
        m = ys[-1]
        year = int(m.group(1))
        s = (" " + s)[:m.start()]
    q = _QUALITY.search(s)
    if q:
        s = s[:q.start()]
    s = _tidy(s.strip(" (-["))
    return (s or _tidy(stem)), year


def parse_episode(stem: str, parents: list[str]) -> tuple[str, int, int]:
    """(show, season, episode); parents is the folder names from the linked folder down to the file."""
    m = _SXXEYY.search(stem)
    season = episode = 0
    show = ""
    if m:
        season = int(m.group(1) or m.group(3))
        episode = int(m.group(2) or m.group(4))
        show = _tidy(stem[:m.start()])
        show = re.sub(r"\(?\b(?:19|20)\d{2}\b\)?$", "", show).strip(" -")
    if not show:
        for p in reversed(parents):
            if p and not _SEASON_DIR.match(p.strip()):
                show = clean_movie(p)[0]
                break
    if not season:
        for p in reversed(parents):
            sm = re.match(r"^(?:season|series|s)[ ._-]?(\d+)$", p.strip(), re.I)
            if sm:
                season = int(sm.group(1))
                break
    return show or "Unknown show", season, episode


def _get(url: str, timeout: float = 10) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(8 * 1024 * 1024)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def find_movie_poster(title: str, year: int = 0) -> bytes | None:
    """The film's poster: find its Wikipedia article, then take the picture from the article's summary."""
    q = urllib.parse.urlencode({"action": "query", "format": "json", "list": "search", "srlimit": 8,
                                "srsearch": f"{title} {year or ''} film".strip()})
    hits = (json.loads(_get("https://en.wikipedia.org/w/api.php?" + q)).get("query") or {}).get("search", [])
    want = _norm(title)
    best = None
    for h in hits:
        name = h.get("title", "")
        if _norm(re.sub(r"\s*\([^)]*\)\s*$", "", name)) != want:
            continue
        low = name.lower()
        if "(" in name and "film)" not in low and not (year and str(year) in low):
            continue                                            # "Heat (TV series)", "Dune (novel)"...
        score = (bool(year) and str(year) in low) * 4 + ("film)" in low) * 2 + ("(" not in name)
        if best is None or score > best[0]:
            best = (score, name)
    if not best:
        return None
    page = urllib.parse.quote(best[1].replace(" ", "_"), safe="()_,'")
    thumb = (json.loads(_get("https://en.wikipedia.org/api/rest_v1/page/summary/" + page)).get("thumbnail") or {}).get("source")
    return _get(thumb) if thumb else None


def find_show_poster(name: str) -> bytes | None:
    q = urllib.parse.urlencode({"q": name})
    try:
        d = json.loads(_get("https://api.tvmaze.com/singlesearch/shows?" + q))
    except urllib.error.HTTPError as e:                      # 404: no such show
        if e.code == 404:
            return None
        raise
    got, want = _norm(d.get("name", "")), _norm(name)
    if not (got == want or got.startswith(want + " ") or want.startswith(got + " ")):
        return None                                           # TVmaze guessed at a different show: better no poster
    img = (d.get("image") or {})
    url = img.get("medium") or img.get("original")
    return _get(url) if url else None


class CoverCache:
    """Saved pictures on disk, plus a note of what could not be found so it is not asked again every start."""

    RETRY_AFTER = 7 * 86400

    def __init__(self, folder):
        self.dir = str(folder)
        os.makedirs(self.dir, exist_ok=True)
        self._misses_path = os.path.join(self.dir, "misses.json")
        try:
            with open(self._misses_path, encoding="utf-8") as f:
                self.misses: dict[str, float] = json.load(f)
        except (OSError, ValueError):
            self.misses = {}

    def path(self, key: str) -> str:
        return os.path.join(self.dir, hashlib.sha1(key.encode("utf-8")).hexdigest() + ".img")

    def have(self, key: str) -> str | None:
        p = self.path(key)
        return p if os.path.isfile(p) and os.path.getsize(p) > 200 else None

    def known_missing(self, key: str) -> bool:
        return time.time() - self.misses.get(key, 0) < self.RETRY_AFTER

    def save(self, key: str, data: bytes) -> str:
        p = self.path(key)
        with open(p, "wb") as f:
            f.write(data)
        self.misses.pop(key, None)
        return p

    def miss(self, key: str) -> None:
        self.misses[key] = time.time()
        try:
            with open(self._misses_path, "w", encoding="utf-8") as f:
                json.dump(self.misses, f)
        except OSError:
            pass


def movie_key(title: str, year: int) -> str:
    return f"movie|{_norm(title)}|{year or 0}"


def show_key(name: str) -> str:
    return f"show|{_norm(name)}"
