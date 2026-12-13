import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from seedster import library  # noqa: E402


def touch(path: Path, size: int = 10 * 1024 * 1024):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)


class LibraryTests(unittest.TestCase):
    def test_classify(self):
        c = library.classify
        self.assertEqual(c("Dune.2021.1080p.mkv"), "movies")
        self.assertEqual(c("Show.S02E05.720p.mp4"), "tv")
        self.assertEqual(c("Show/Season 1/Pilot.mkv"), "tv")
        self.assertEqual(c("show 3x04.avi"), "tv")
        self.assertEqual(c("song.FLAC"), "music")
        self.assertEqual(c("pic.JPG"), "images")
        self.assertIsNone(c("readme.txt"))
        self.assertIsNone(c("movie.mkv.part"))

    def test_scan_sorts_files_into_the_four_tabs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            touch(root / "Films" / "Heat.1995.mkv")
            touch(root / "Films" / "Heat.1995.sample.mkv")                   # a sample: hidden
            touch(root / "Films" / "tiny.mp4", 1000)                          # too small to be a movie
            touch(root / "Shows" / "Lost" / "Season 1" / "Pilot.mkv")
            touch(root / "Shows" / "Other.S01E02.mkv")
            touch(root / "Music" / "a.mp3", 1000)
            touch(root / "Music" / "unfinished.mp3.part", 1000)
            touch(root / "Pics" / "x.png", 1000)
            touch(root / "notes.txt", 1000)
            touch(root / "empty.mp3", 0)
            res = library.scan([str(root), str(root)])                         # a folder linked twice counts once
            self.assertEqual([r["name"] for r in res["movies"]], ["Heat.1995"])
            self.assertEqual(sorted(r["name"] for r in res["tv"]), ["Other.S01E02", "Pilot"])
            self.assertEqual([r["name"] for r in res["music"]], ["a"])
            self.assertEqual([r["name"] for r in res["images"]], ["x"])

    def test_missing_folders_and_depth_are_safe(self):
        self.assertEqual(library.scan(["Z:/no/such/folder", ""]), {k: [] for k in library.KINDS})
        with tempfile.TemporaryDirectory() as d:
            deep = Path(d).joinpath(*"abcdefghijkl")
            touch(deep / "far.mp3", 1000)
            self.assertEqual(library.scan([d])["music"], [])

    def test_library_folders_are_deduplicated(self):
        cfg = {"engine": {}, "save_locations": ["C:/Media", "c:/media", "D:/More"]}
        self.assertEqual(library.library_folders(cfg, "C:/Media"), ["C:/Media", "D:/More"])


if __name__ == "__main__":
    unittest.main()


class CoverNameTests(unittest.TestCase):
    def test_clean_movie_names(self):
        from seedster import covers as c
        self.assertEqual(c.clean_movie("Dune.2021.1080p.BluRay.x264-GRP"), ("Dune", 2021))
        self.assertEqual(c.clean_movie("The Matrix (1999) [1080p]"), ("The Matrix", 1999))
        self.assertEqual(c.clean_movie("1917.2019.720p.WEBRip"), ("1917", 2019))
        self.assertEqual(c.clean_movie("Blade Runner 2049 2017 2160p UHD"), ("Blade Runner 2049", 2017))
        self.assertEqual(c.clean_movie("Toy_Story_3_720p"), ("Toy Story 3", 0))

    def test_parse_episode(self):
        from seedster import covers as c
        self.assertEqual(c.parse_episode("Breaking.Bad.S02E05.720p", []), ("Breaking Bad", 2, 5))
        self.assertEqual(c.parse_episode("Pilot", ["Lost", "Season 1"]), ("Lost", 1, 0))
        self.assertEqual(c.parse_episode("show 3x04", []), ("show", 3, 4))

    def test_cache_remembers_misses_and_pictures(self):
        import tempfile
        from seedster import covers as c
        with tempfile.TemporaryDirectory() as d:
            cc = c.CoverCache(d)
            k = c.movie_key("Dune", 2021)
            self.assertIsNone(cc.have(k))
            self.assertFalse(cc.known_missing(k))
            cc.miss(k)
            self.assertTrue(c.CoverCache(d).known_missing(k))          # survives a restart
            cc.save(k, b"x" * 500)
            self.assertTrue(cc.have(k))
            self.assertFalse(cc.known_missing(k))
