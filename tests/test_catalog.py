import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wirelime import catalog, sources  # noqa: E402


class CatalogTests(unittest.TestCase):
    def test_entries_are_valid(self):
        ids = set()
        for e in catalog.CATALOG:
            self.assertNotIn(e["id"], ids)
            ids.add(e["id"])
            self.assertIn("{query}", e["url"])
            self.assertIn(e["type"], sources.SOURCE_TYPES)
            cfg = catalog.catalog_cfg(e)
            sources.make_source(cfg)  # constructs
            self.assertTrue(catalog.is_added([cfg], e))
            self.assertFalse(catalog.is_added([], e))

    def test_catalog_cfg_is_a_copy(self):
        e = catalog.CATALOG[0]
        c = catalog.catalog_cfg(e)
        c["options"]["title"] = "changed"
        self.assertNotEqual(e["options"]["title"], "changed")

    def test_tpb_json_with_placeholder_and_trackers(self):
        tpb = next(e for e in catalog.CATALOG if e["id"] == "cat-tpb")
        none = json.dumps([{"id": "0", "name": "No results returned", "info_hash": "0" * 40,
                            "leechers": "0", "seeders": "0", "size": "0", "category": "0"}]).encode()
        with mock.patch.object(sources, "http_get", return_value=none):
            self.assertEqual(sources.make_source(catalog.catalog_cfg(tpb)).search("zzz"), [])
        some = json.dumps([{"id": "1", "name": "Linux Mint 22", "info_hash": "AB" * 20, "leechers": "4",
                            "seeders": "120", "size": "2800000000", "category": "400"}]).encode()
        with mock.patch.object(sources, "http_get", return_value=some):
            r = sources.make_source(catalog.catalog_cfg(tpb)).search("mint")[0]
        self.assertEqual((r.title, r.seeds, r.leeches, r.size), ("Linux Mint 22", 120, 4, 2800000000))
        self.assertTrue(r.link.startswith("magnet:?xt=urn:btih:" + "AB" * 20 + "&dn=Linux%20Mint%2022&tr=udp"))


if __name__ == "__main__":
    unittest.main()


class CategoryTests(unittest.TestCase):
    def check(self, kind, title, expected):
        self.assertEqual(sources.categorize(kind, title), expected, f"{kind!r} / {title!r}")

    def test_site_categories(self):
        self.check("205", "x", "TV")                      # Pirate Bay: TV shows
        self.check("201", "x", "Movies")
        self.check("207", "x", "Movies")
        self.check("101", "x", "Music")
        self.check("203", "x", "Music")                   # music videos
        self.check("401", "x", "Games")
        self.check("501", "x", "Adult")
        self.check("601", "x", "Books")
        self.check("699", "x", "Other")
        self.check("movies", "x", "Movies")               # Internet Archive media types
        self.check("audio", "x", "Music")
        self.check("etree", "x", "Music")
        self.check("texts", "x", "Books")
        self.check("software", "x", "Software")
        self.check("image", "x", "Images")
        self.check("Anime - English-translated", "x", "Anime")   # Nyaa
        self.check("Literature - Raw", "x", "Books")
        self.check("Audio - Lossless", "x", "Music")
        self.check("Software - Games", "x", "Games")
        self.check("Live Action - Raw", "x", "Movies")

    def test_title_fallback(self):
        self.check("", "Show.Name.S02E05.1080p.WEB-DL.x265", "TV")
        self.check("", "Great.Film.2023.2160p.BluRay.x265", "Movies")
        self.check("", "Artist - Album (2020) [FLAC]", "Music")
        self.check("", "Some Game v1.2 [FitGirl Repack]", "Games")
        self.check("", "ubuntu-24.04-desktop-amd64.iso", "Software")
        self.check("", "A Novel (epub)", "Books")
        self.check("", "[SubsPlease] Frieren - 05 (1080p)", "Anime")
        self.check("", "xxx something", "Adult")
        self.check("", "holiday notes", "Other")

    def test_result_property(self):
        r = sources.Result("x.S01E01.720p", "S", "magnet:?xt=urn:btih:aa", kind="")
        self.assertEqual(r.category, "TV")
        self.assertIn("Other", sources.CATEGORIES)


class ThemeTests(unittest.TestCase):
    def test_every_theme_builds_and_glass_is_special(self):
        from wirelime.themes import THEMES, stylesheet, DEFAULT_THEME
        for name, t in THEMES.items():
            self.assertTrue(stylesheet(t), name)
        self.assertEqual(DEFAULT_THEME, "Black Glass")
        self.assertIn("glassroot", stylesheet(THEMES["Black Glass"]))
        self.assertNotIn("glassroot", stylesheet(THEMES["Lime Dark"]))
        self.assertIn("Glass Lime", THEMES)
