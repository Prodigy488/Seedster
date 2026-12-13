"""Ready-made sites that can be added with one click.

Only sites that were checked to work with an app like Seedster are listed.  Many popular
indexers block apps with bot protection; for those, use the Prowlarr or Jackett presets in
the Add site dialog.  Seedster is content-neutral: only download what you have the right to.
"""
from __future__ import annotations

import copy

_TRACKERS = "".join("&tr=" + t for t in (
    "udp%3A%2F%2Ftracker.opentrackr.org%3A1337%2Fannounce",
    "udp%3A%2F%2Fopen.stealth.si%3A80%2Fannounce",
    "udp%3A%2F%2Ftracker.torrent.eu.org%3A451%2Fannounce",
    "udp%3A%2F%2Fexodus.desync.com%3A6969%2Fannounce",
))

CATALOG: list[dict] = [
    {
        "id": "cat-tpb",
        "name": "The Pirate Bay",
        "blurb": "General index of every kind of file. Large and mixed in quality; check the health stars.",
        "type": "json",
        "url": "https://apibay.org/q.php?q={query}",
        "options": {
            "results_path": "", "title": "name", "size": "size", "seeds": "seeders",
            "leeches": "leechers", "kind": "category",
            "link_template": "magnet:?xt=urn:btih:{info_hash}&dn={title_q}" + _TRACKERS,
        },
    },
    {
        "id": "cat-knaben",
        "name": "Knaben",
        "blurb": "Meta-search that gathers results from many indexes in one list.",
        "type": "auto",
        "url": "https://knaben.org/search/{query}/0/1/seeders",
        "options": {},
    },
    {
        "id": "cat-nyaa",
        "name": "Nyaa",
        "blurb": "Anime, manga, music and light novels from Japan and Asia.",
        "type": "rss",
        "url": "https://nyaa.si/?page=rss&q={query}&c=0_0&f=0",
        "options": {},
    },
    {
        "id": "cat-csv",
        "name": "Torrents-CSV",
        "blurb": "Open community database of torrents gathered from the DHT, with seeder counts. No ads, no login.",
        "type": "json",
        "url": "https://torrents-csv.com/service/search?q={query}&size=50",
        "options": {
            "results_path": "torrents", "title": "name", "size": "size_bytes", "seeds": "seeders",
            "leeches": "leechers",
            "link_template": "magnet:?xt=urn:btih:{infohash}&dn={title_q}" + _TRACKERS,
        },
    },
    {
        "id": "cat-bt4g",
        "name": "BT4G",
        "blurb": "Large DHT search engine. It doesn't publish seeder counts, so results show no health stars.",
        "type": "rss",
        "url": "https://bt4gprx.com/search?q={query}&page=rss",
        "options": {},
    },
]


def catalog_cfg(entry: dict) -> dict:
    """The source config saved for a catalog entry."""
    return {"id": entry["id"], "name": entry["name"], "type": entry["type"], "enabled": True,
            "builtin": False, "url": entry["url"], "options": copy.deepcopy(entry["options"]),
            "from_catalog": True}


def is_added(sources: list[dict], entry: dict) -> bool:
    return any(s.get("id") == entry["id"] or s.get("url") == entry["url"] for s in sources)
