"""Work out a site's search address from just its home page address.

Tries, in order: the site's advertised OpenSearch description, the search form on its home page, and a short
list of very common search URL shapes. Each candidate is tried for real with a probe search, and the first one
that returns results wins. Nothing here gets around a site's blocking: if the site refuses an app, we say so.
"""
from __future__ import annotations

import re
import urllib.parse
from html import unescape
from html.parser import HTMLParser
from typing import Callable

from .sources import FetchError, http_get, make_source

PROBE = "linux"
COMMON = [  # (relative url, source type)
    ("/?s={query}", "auto"),
    ("/search/{query}/", "auto"),
    ("/search/{query}/1/", "auto"),
    ("/search?q={query}", "auto"),
    ("/search?query={query}", "auto"),
    ("/?q={query}", "auto"),
    ("/search.php?q={query}", "auto"),
    ("/?search={query}", "auto"),
    ("/?s={query}&feed=rss2", "rss"),
]
_QUERY_NAMES = ("q", "s", "search", "query", "keyword", "keywords", "k", "term", "terms", "name", "searchterm", "nm")


class NotFound(Exception):
    """Discovery finished without finding a working search."""


def _origin(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def _normalise(url: str) -> str:
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    return url


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[dict] = []
        self.forms: list[dict] = []
        self.title = ""
        self.site_name = ""
        self._form = None
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "link" and "search" in a.get("rel", "").lower().split():
            self.links.append(a)
        elif tag == "meta" and a.get("property") == "og:site_name":
            self.site_name = a.get("content", "")
        elif tag == "title":
            self._in_title = True
        elif tag == "form":
            self._form = {"action": a.get("action", ""), "method": a.get("method", "get").lower(),
                          "attrs": a, "inputs": []}
            self.forms.append(self._form)
        elif tag == "input" and self._form is not None:
            self._form["inputs"].append(a)

    def handle_endtag(self, tag):
        if tag == "form":
            self._form = None
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title and not self.title:
            self.title = data.strip()


def _site_name(page: _Page, url: str) -> str:
    host = urllib.parse.urlsplit(url).netloc.removeprefix("www.")
    raw = page.site_name or (re.split(r"\s[-|–—:]\s", page.title)[0] if page.title else "")
    name = unescape(raw).strip()
    return name if 2 <= len(name) <= 40 else host


def _opensearch_templates(page: _Page, base: str, log) -> list[tuple[str, str]]:
    out = []
    for link in page.links:
        if "opensearch" not in link.get("type", "").lower() or not link.get("href"):
            continue
        try:
            xml = http_get(urllib.parse.urljoin(base, link["href"]), timeout=15).decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001 - a broken description just means we try the next idea
            log(f"Couldn't read the site's search description ({e})")
            continue
        for m in re.finditer(r"<Url\b([^>]*)>", xml, re.I):
            attrs = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
            tpl = unescape(attrs.get("template", ""))
            if "{searchTerms" not in tpl:
                continue
            tpl = re.sub(r"[&?][^&=]+=\{[^}]*\?\}", "", tpl)           # drop optional parameters
            tpl = re.sub(r"\{searchTerms\??\}", "{query}", tpl)
            tpl = re.sub(r"\{startPage\??\}", "1", tpl)
            tpl = re.sub(r"\{startIndex\??\}", "0", tpl)
            tpl = re.sub(r"\{count\??\}", "50", tpl)
            tpl = re.sub(r"\{(?!query\})[A-Za-z:]+\??\}", "", tpl)
            if "?" not in tpl and "&" in tpl:
                tpl = tpl.replace("&", "?", 1)
            kind = "rss" if re.search(r"rss|atom|xml", attrs.get("type", ""), re.I) else "auto"
            out.append((urllib.parse.urljoin(base, tpl), kind))
    return out


def _form_templates(page: _Page, base: str) -> list[tuple[str, str]]:
    scored = []
    for f in page.forms:
        if f["method"] != "get":
            continue
        blob = " ".join(f["attrs"].get(k, "") for k in ("id", "class", "role", "action")).lower()
        texts = [i for i in f["inputs"] if i.get("name") and i.get("type", "text").lower() in ("search", "text", "")]
        field = next((i["name"] for i in texts if i.get("type", "").lower() == "search"), None)
        field = field or next((i["name"] for i in texts if i["name"].lower() in _QUERY_NAMES), None)
        if not field and len(texts) == 1 and "search" in blob:
            field = texts[0]["name"]
        if not field:
            continue
        score = (2 if "search" in blob else 0) + (1 if any(i.get("type") == "search" for i in f["inputs"]) else 0)
        extra = "".join(f"&{urllib.parse.quote(i['name'])}={urllib.parse.quote(i.get('value', ''))}"
                        for i in f["inputs"] if i.get("type") == "hidden" and i.get("name"))
        action = urllib.parse.urljoin(base, f["action"] or "")
        action = action.split("?")[0]
        scored.append((score, f"{action}?{urllib.parse.quote(field)}={{query}}{extra}"))
    scored.sort(key=lambda s: -s[0])
    return [(u, "auto") for _, u in scored]


def _candidates(home: str, page: _Page, log) -> list[tuple[str, str]]:
    seen, out = set(), []
    folder = home.split("?")[0].rsplit("/", 1)[0] + "/"   # keep a site that lives in a sub-folder working
    pool = (_opensearch_templates(page, home, log) + _form_templates(page, home)
            + [(folder + path.lstrip("/"), kind) for path, kind in COMMON])
    for url, kind in pool:
        if url not in seen:
            seen.add(url)
            out.append((url, kind))
    return out[:10]


def discover(url: str, log: Callable[[str], None] = lambda _m: None) -> dict:
    """Return a source config for ``url`` (a site's home page), or raise FetchError / NotFound."""
    url = _normalise(url)
    if "{query}" in url:
        raise ValueError("That address already says where the search word goes.")
    home = url if urllib.parse.urlsplit(url).path else url + "/"
    log("Opening the site…")
    html = http_get(home, timeout=20).decode("utf-8", "replace")
    page = _Page()
    page.feed(html)
    name = _site_name(page, _origin(home) + "/")
    tried = 0
    for cand, kind in _candidates(home, page, log):
        tried += 1
        log(f"Trying a search ({tried})…")
        cfg = {"id": "", "name": name, "type": kind, "enabled": True, "builtin": False, "url": cand, "options": {}}
        try:
            res = make_source(cfg).search(PROBE, 8)
        except Exception:  # noqa: BLE001 - this guess didn't work; try the next one
            continue
        if res:
            cfg["_found"] = len(res)
            return cfg
    raise NotFound(f"I couldn't find a search that works on {urllib.parse.urlsplit(home).netloc}. "
                   "It may not list torrents, may need a login, or may show results with scripts the app can't run.")
