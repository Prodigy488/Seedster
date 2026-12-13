"""Search sources.

Built in: the Internet Archive.  Users can add their own sites as one of:

* ``auto``  - any web page that lists torrents: Seedster finds the magnet links,
              sizes, seeders and leechers by itself (best effort)
* ``rss``   - Torznab / RSS feeds (Jackett, Prowlarr, many trackers)
* ``json``  - any JSON API, with field names you map yourself
* ``html``  - a web page scraped with your own regular expression

The URL for custom sources contains ``{query}`` where the search text goes.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import zlib
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html import unescape

from . import __version__

UA = f"Seedster/{__version__}"


class FetchError(Exception):
    """A network problem with a message that is fine to show the user."""


@dataclass
class Result:
    title: str
    source: str
    link: str  # magnet: URI, .torrent URL, or a page that contains a magnet link
    size: int = 0
    seeds: int | None = None
    leeches: int | None = None
    kind: str = ""

    @property
    def health(self) -> int | None:
        return health_stars(self.seeds, self.leeches)

    @property
    def category(self) -> str:
        return categorize(self.kind, self.title)


def health_stars(seeds: int | None, leeches: int | None) -> int | None:
    """0-5 rating of how likely a torrent is to download well."""
    if seeds is None:
        return None
    if seeds <= 0:
        return 0
    stars = 1 if seeds < 3 else 2 if seeds < 10 else 3 if seeds < 50 else 4 if seeds < 200 else 5
    if leeches and leeches > seeds * 3 and stars > 1:
        stars -= 1  # lots of people competing for few seeds
    return stars


# ---------------------------------------------------------------- categories
CATEGORIES = ["Movies", "TV", "Video", "Music", "Games", "Software", "Books", "Anime", "Images", "Adult", "Other"]

_KIND_WORDS = (  # (category, words found in the site's own category text), checked in order
    ("Adult", ("xxx", "adult", "porn", "erotic", "hentai")),
    ("Anime", ("anime", "manga raw")),
    ("Images", ("picture", "image", "photo", "wallpaper", "gallery", "artwork")),
    ("TV", ("tv", "television", "series", "episode")),
    ("Video", ("documentar", "tutorial", "footage", "stock video", "clip")),
    ("Movies", ("movie", "film", "video", "live action", "dvd", "bluray")),
    ("Music", ("music", "audio", "etree", "flac", "mp3", "album", "lossless")),
    ("Games", ("game",)),
    ("Software", ("software", "app", "program", "windows", "linux", "mac", "android", "ios", "operating")),
    ("Books", ("book", "text", "literature", "comic", "manga", "magazine", "ebook", "pdf", "epub")),
)
_TPB = {"1": "Music", "3": "Software", "4": "Games", "5": "Adult"}  # first digit of The Pirate Bay codes
_TITLE_RULES = (
    ("Adult", re.compile(r"\b(xxx|porn|18\+|nsfw|onlyfans)\b", re.I)),
    ("TV", re.compile(r"\bS\d{1,2}\s?E\d{1,3}\b|\bSeason[ .]\d+|\bComplete[ .]Series\b|\b\d{1,2}x\d{2}\b", re.I)),
    ("Anime", re.compile(r"^\[[^\]]+\]\s.+\s-\s\d{2,4}(v\d)?\s|\banime\b", re.I)),
    ("Books", re.compile(r"\b(epub|mobi|azw3?|ebook|cbz|cbr|pdf)\b", re.I)),
    ("Images", re.compile(r"\b(wallpapers?|photos?|pictures?|jpe?g|png|hdri|textures?|stock photos?|clip ?art|photograph(y|s)|icon packs?|artwork)\b", re.I)),
    ("Music", re.compile(r"\b(flac|mp3|discography|320\s?kbps|v0|lossless|album|ost)\b", re.I)),
    ("Video", re.compile(r"\b(documentary|documentaries|tutorials?|video course|concert|clips?|footage|webcam|vlog|youtube)\b", re.I)),
    ("Games", re.compile(r"\b(repack|fitgirl|codex|gog|steam|nintendo|ps[2345]|xbox|game)\b", re.I)),
    ("Movies", re.compile(r"\b(2160p|1080p|720p|480p|4k|blu-?ray|brrip|bdrip|web-?dl|webrip|hdrip|dvdrip|x26[45]|hevc)\b", re.I)),
    ("Software", re.compile(r"\b(iso|setup|installer|portable|crack|keygen|x64|x86|amd64|linux|ubuntu|debian|windows|macos)\b", re.I)),
)


def categorize(kind: str, title: str = "") -> str:
    """Map a site's own category (code or text) or, failing that, the title, onto CATEGORIES."""
    k = (kind or "").strip().lower()
    if k.isdigit() and len(k) == 3:  # The Pirate Bay style codes
        if k in ("205", "208"):
            return "TV"
        if k == "299":
            return "Video"
        if k[0] == "2":
            return "Music" if k == "203" else "Movies"
        if k in ("601", "602"):
            return "Books"
        if k in ("603", "604"):
            return "Images"
        if k[0] in _TPB:
            return _TPB[k[0]]
        return "Other"
    for cat, words in _KIND_WORDS:
        if any(w in k for w in words):
            return cat
    if k in ("data", "web", "collection"):
        return "Other"
    for cat, rx in _TITLE_RULES:
        if rx.search(title or ""):
            return cat
    return "Other"


# ---------------------------------------------------------------- helpers
def _http_message(code: int, url: str) -> str:
    host = urllib.parse.urlsplit(url).netloc
    if code in (401, 403):
        if host.endswith("archive.org"):
            return ("The Internet Archive won't let anyone download this item (HTTP %d). "
                    "It is restricted, borrow-only or removed." % code)
        return (f"{host} refused the request (HTTP {code}). Many sites block apps and only serve "
                "real browsers. If this one does, add it through Prowlarr or Jackett instead.")
    if code == 404:
        return f"Not found on {host} (HTTP 404). For the Internet Archive this means the item has no torrent."
    if code == 429:
        return f"{host} says too many requests (HTTP 429). Wait a minute and try again."
    return f"{host} returned HTTP {code}."


def http_get(url: str, timeout: float = 15.0, max_bytes: int = 32 * 1024 * 1024) -> bytes:
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Only http(s) URLs are allowed, got {scheme or 'none'!r}")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "gzip, deflate"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(max_bytes + 1)
            enc = (resp.headers.get("Content-Encoding") or "").lower()
        if enc == "gzip":
            data = zlib.decompress(data, 16 + zlib.MAX_WBITS)
        elif enc == "deflate":
            try:
                data = zlib.decompress(data)
            except zlib.error:
                data = zlib.decompress(data, -zlib.MAX_WBITS)
    except urllib.error.HTTPError as e:
        raise FetchError(_http_message(e.code, url)) from e
    except urllib.error.URLError as e:
        host = urllib.parse.urlsplit(url).netloc
        raise FetchError(f"Couldn't reach {host}: {e.reason}") from e
    except TimeoutError as e:
        raise FetchError("The site took too long to answer.") from e
    if len(data) > max_bytes:
        raise ValueError("Response too large")
    return data


_UNITS = {"b": 1, "kb": 1024, "kib": 1024, "mb": 1024**2, "mib": 1024**2,
          "gb": 1024**3, "gib": 1024**3, "tb": 1024**4, "tib": 1024**4}


def parse_size(v) -> int:
    if v is None:
        return 0
    if isinstance(v, (int, float)):
        return int(v)
    m = re.match(r"^\s*([\d.]+)\s*([a-zA-Z]*)\s*$", str(v).replace(",", ""))
    if not m:
        return 0
    try:
        return int(float(m.group(1)) * _UNITS.get(m.group(2).lower() or "b", 1))
    except ValueError:
        return 0


def to_int(v) -> int | None:
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (TypeError, ValueError):
        return None


def dig(obj, path: str):
    """Follow a dotted path ("data.0.name") through dicts and lists."""
    if not path:
        return obj
    for part in path.split("."):
        if isinstance(obj, list):
            try:
                obj = obj[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(obj, dict):
            obj = obj.get(part)
        else:
            return None
    return obj


def dig_first(obj, paths: str):
    """Like dig, but ``paths`` may be several comma-separated fields; first non-empty wins."""
    for p in paths.split(","):
        v = dig(obj, p.strip())
        if v not in (None, "", []):
            return v
    return None


def fill_query(url: str, query: str) -> str:
    if "{query}" not in url:
        raise ValueError("The URL must contain {query} where the search text goes, "
                         "e.g. https://site.example/search/{query}/1/")
    return url.replace("{query}", urllib.parse.quote_plus(query))


def magnet_from_hash(info_hash: str, title: str) -> str:
    return f"magnet:?xt=urn:btih:{info_hash}&dn={urllib.parse.quote(title)}"


# ---------------------------------------------------------------- sources
class Source:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.name = cfg.get("name") or "Source"

    def search(self, query: str, limit: int = 60) -> list[Result]:
        raise NotImplementedError


class InternetArchiveSource(Source):
    API = "https://archive.org/advancedsearch.php"

    def search(self, query, limit=60):
        # Collections and accounts are folders, and restricted (borrow-only) items refuse
        # downloads with HTTP 403 - leave both out.
        q = f"({query}) AND NOT mediatype:(collection OR account) AND NOT access-restricted-item:true"
        params = [("q", q), ("fl[]", "identifier"), ("fl[]", "title"),
                  ("fl[]", "mediatype"), ("fl[]", "item_size"), ("rows", str(limit)),
                  ("page", "1"), ("output", "json"), ("sort[]", "downloads desc")]
        data = json.loads(http_get(self.API + "?" + urllib.parse.urlencode(params)))
        out = []
        for d in data.get("response", {}).get("docs", []):
            ident = d.get("identifier")
            if not ident:
                continue
            title = d.get("title") or ident
            if isinstance(title, list):
                title = title[0] if title else ident
            q = urllib.parse.quote(ident)
            out.append(Result(
                title=str(title), source=self.name,
                link=f"https://archive.org/download/{q}/{q}_archive.torrent",
                size=parse_size(d.get("item_size")), kind=str(d.get("mediatype") or "")))
        return out


class RssSource(Source):
    def search(self, query, limit=60):
        root = ET.fromstring(http_get(fill_query(self.cfg["url"], query)))
        out = []
        for item in root.iter("item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            size = parse_size(item.findtext("size"))
            seeds = leeches = peers = None
            magnet = info_hash = ""
            enc = item.find("enclosure")
            if enc is not None:
                link = enc.get("url") or link
                size = size or parse_size(enc.get("length"))
            for child in item:
                local = child.tag.rsplit("}", 1)[-1].lower()
                if local == "attr":
                    name, val = (child.get("name") or "").lower(), child.get("value")
                elif local in ("seeders", "leechers", "size", "infohash", "peers"):
                    name, val = local, child.text  # e.g. <nyaa:seeders>
                else:
                    continue
                if name == "seeders":
                    seeds = to_int(val)
                elif name in ("leechers", "leeches"):
                    leeches = to_int(val)
                elif name == "peers":
                    peers = to_int(val)
                elif name == "size":
                    size = size or parse_size(val)
                elif name == "magneturl":
                    magnet = val or ""
                elif name == "infohash":
                    info_hash = (val or "").strip()
            if leeches is None and peers is not None and seeds is not None:
                leeches = max(peers - seeds, 0)
            if not magnet and info_hash:
                magnet = magnet_from_hash(info_hash, title)
            link = magnet or link
            if title and link:
                out.append(Result(title, self.name, link, size, seeds, leeches,
                                  (item.findtext("category") or "").strip()))
            if len(out) >= limit:
                break
        return out


class JsonSource(Source):
    def search(self, query, limit=60):
        o = self.cfg.get("options", {})
        data = json.loads(http_get(fill_query(self.cfg["url"], query)))
        rows = dig(data, o.get("results_path", ""))
        if not isinstance(rows, list):
            raise ValueError("results_path does not point at a list")
        out = []
        for row in rows[:limit]:
            if not isinstance(row, dict):
                continue
            title = dig(row, o.get("title", "title"))
            link = dig_first(row, o["link"]) if o.get("link") else None
            tpl = o.get("link_template", "")
            if not link and tpl:
                flat = {k: ("" if v is None else v) for k, v in row.items()}
                flat["title_q"] = urllib.parse.quote(str(title or ""))
                try:
                    link = tpl.format(**flat)
                except (KeyError, IndexError):
                    link = None
            if link and re.search(r"btih:0{40}\b", str(link), re.I):
                continue  # placeholder row some APIs return for "no results"
            if title and link:
                out.append(Result(
                    str(title), self.name, str(link),
                    parse_size(dig(row, o["size"])) if o.get("size") else 0,
                    to_int(dig(row, o["seeds"])) if o.get("seeds") else None,
                    to_int(dig(row, o["leeches"])) if o.get("leeches") else None,
                    str(dig(row, o["kind"]) or "") if o.get("kind") else ""))
        return out


class HtmlSource(Source):
    """Scrape a results page.  The row regex needs named groups ``title`` and
    ``link`` and may also have ``size``, ``seeds``, ``leeches`` and ``kind``."""

    def search(self, query, limit=60):
        url = fill_query(self.cfg["url"], query)
        page = http_get(url).decode("utf-8", "replace")
        rx = re.compile(self.cfg.get("options", {}).get("row_regex", ""),
                        re.IGNORECASE | re.DOTALL)
        if not {"title", "link"} <= set(rx.groupindex):
            raise ValueError("row_regex needs (?P<title>...) and (?P<link>...) groups")
        out = []
        for m in rx.finditer(page):
            g = m.groupdict()
            title = re.sub(r"<[^>]+>", "", unescape(g.get("title") or "")).strip()
            link = unescape((g.get("link") or "").strip())
            if not link.startswith("magnet:"):
                link = urllib.parse.urljoin(url, link)
            if title and link:
                out.append(Result(title, self.name, link, parse_size(g.get("size")),
                                  to_int(g.get("seeds")), to_int(g.get("leeches")),
                                  (g.get("kind") or "").strip()))
            if len(out) >= limit:
                break
        return out


# ---------------------------------------------------------------- auto-detect
_MAGNET_RE = re.compile(r"magnet:\?xt=urn:bt(?:ih|mh):[^\"'<>\s]+", re.I)
_SIZE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s?([KMGT]i?B)\b", re.I)
_ROW_RE = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.I | re.S)
_CELL_RE = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.I | re.S)
_ANCHOR_RE = re.compile(r"<a\b[^>]*?href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
_TORRENT_HREF_RE = re.compile(r"href=[\"']([^\"']+?\.torrent(?:\?[^\"']*)?)[\"']", re.I)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _magnet_title(magnet: str) -> str:
    qs = urllib.parse.parse_qs(urllib.parse.urlsplit(magnet).query)
    return (qs.get("dn") or [""])[0].strip()


def _class_number(row: str, word: str) -> int | None:
    m = re.search(r"<t[dh]\b[^>]*class=[\"'][^\"']*%s[^\"']*[\"'][^>]*>(.*?)</t[dh]>" % word, row, re.I | re.S)
    return to_int(_text(m.group(1))) if m else None


def _row_stats(row_html: str) -> tuple[int, int | None, int | None]:
    cells = [_text(c) for c in _CELL_RE.findall(row_html)]
    size = 0
    for c in cells:
        m = _SIZE_RE.search(c)
        if m:
            size = parse_size(m.group(1) + m.group(2))
            break
    seeds, leeches = _class_number(row_html, "seed"), _class_number(row_html, "leech")
    if seeds is None:
        nums = [to_int(c) for c in cells if re.fullmatch(r"[\d,]+", c)]
        if nums:
            seeds = nums[0]
            leeches = nums[1] if len(nums) > 1 else leeches
    return size, seeds, leeches


class AutoSource(Source):
    """Reads a normal results page and works out the columns by itself."""

    def search(self, query, limit=60):
        url = fill_query(self.cfg["url"], query)
        page = http_get(url).decode("utf-8", "replace")
        rows = _ROW_RE.findall(page)
        out, seen = [], set()

        def add(res: Result):
            if res.link not in seen and res.title:
                seen.add(res.link)
                out.append(res)

        for row in rows:
            text = unescape(row)
            m = _MAGNET_RE.search(text)
            link = m.group(0) if m else None
            if not link:
                t = _TORRENT_HREF_RE.search(text)
                link = urllib.parse.urljoin(url, t.group(1)) if t else None
            if not link:
                continue
            title = _magnet_title(link) if link.startswith("magnet:") else ""
            if not title:
                anchors = [_text(a[1]) for a in _ANCHOR_RE.findall(text) if not a[0].startswith("magnet:")]
                title = max(anchors, key=len, default="")
            size, seeds, leeches = _row_stats(row)
            add(Result(title, self.name, link, size, seeds, leeches))

        if not out:  # magnets outside of table rows
            for link in dict.fromkeys(_MAGNET_RE.findall(unescape(page))):
                add(Result(_magnet_title(link) or link[:60], self.name, link))

        if not out:  # sites that only show the magnet on each torrent's own page
            for row in rows:
                text = unescape(row)
                size, seeds, leeches = _row_stats(row)
                anchors = [(h, _text(t)) for h, t in _ANCHOR_RE.findall(text) if not h.startswith(("#", "javascript"))]
                if size and anchors and seeds is not None:
                    href, title = max(anchors, key=lambda a: len(a[1]))
                    add(Result(title, self.name, urllib.parse.urljoin(url, href), size, seeds, leeches, "page"))

        if not out:
            raise ValueError("No torrents found on that page. Check the URL by searching on the site "
                             "yourself, or the site may block apps (then use Prowlarr or Jackett).")
        return out[:limit]


SOURCE_TYPES = {
    "internet_archive": InternetArchiveSource,
    "auto": AutoSource,
    "rss": RssSource,
    "json": JsonSource,
    "html": HtmlSource,
}

TYPE_LABELS = {
    "internet_archive": "Internet Archive",
    "auto": "Any website (auto-detect)",
    "rss": "Torznab / RSS feed",
    "json": "JSON API",
    "html": "Web page (regex)",
}


def make_source(cfg: dict) -> Source:
    return SOURCE_TYPES[cfg["type"]](cfg)


_CACHE: dict[tuple, tuple[float, list]] = {}
CACHE_SECONDS = 600


def cached_search(cfg: dict, query: str, limit: int = 60) -> list[Result]:
    """Same site + same words within ten minutes: answer instantly from memory."""
    key = (cfg.get("id") or cfg.get("url") or cfg.get("type"), cfg.get("url"), query.strip().lower(), limit)
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return list(hit[1])
    res = make_source(cfg).search(query, limit)
    _CACHE[key] = (time.monotonic(), res)
    if len(_CACHE) > 200:
        _CACHE.pop(next(iter(_CACHE)))
    return list(res)
